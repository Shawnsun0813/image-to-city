#!/usr/bin/env python3
"""Quantitative Architectural & Townscape Audit for Cold-Start Cities.

Evaluates a compiled city (`<city>/spec.json` + `<city>/build/layout.json`)
against six canonical metrics derived from primary reference texts:
1. Ashihara `D/H` street enclosure distribution & frontage coverage (`25 pts`)
2. Caniggia pertinent-strip terrace efficiency & bare-lawn check (`20 pts`)
3. Ashihara `18°-27°` primary landmark elevation angle & dominance (`15 pts`)
4. Ashihara/Jacobs `W/D` bay ratio, doorway cadence & party-wall gap (`20 pts`)
5. Cullen serial-vision deflection, connectivity & 60 m straight-run check (`20 pts`)
6. Composite Architectural Health Score (`0-100`) + Top 3 prescriptions.

By default this script is STRICTLY READ-ONLY and prints to stdout without
writing into `<city>/build/`. Pass `--write` to write
`<city>/build/architect_metrics.json`, or `--out <path>` for a custom path.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import statistics
import sys
from typing import Any


@dataclass(frozen=True)
class OBB2D:
    """Oriented 2D bounding box in world `(x, z)` meters."""

    obj_id: str
    kind: str  # "building" | "landmark"
    rule_id: str
    cx: float
    cz: float
    cos_y: float
    sin_y: float
    half_w: float
    half_d: float
    base_y: float
    eave_h: float
    apex_y: float
    min_x: float
    max_x: float
    min_z: float
    max_z: float

    @classmethod
    def from_box(
        cls,
        obj_id: str,
        kind: str,
        rule_id: str,
        cx: float,
        cz: float,
        yaw_rad: float,
        w: float,
        d: float,
        base_y: float,
        eave_h: float,
        apex_y: float,
    ) -> OBB2D:
        cy = math.cos(yaw_rad)
        sy = math.sin(yaw_rad)
        hw = max(0.05, w * 0.5)
        hd = max(0.05, d * 0.5)
        rx = abs(cy) * hw + abs(sy) * hd
        rz = abs(sy) * hw + abs(cy) * hd
        return cls(
            obj_id=obj_id,
            kind=kind,
            rule_id=rule_id,
            cx=cx,
            cz=cz,
            cos_y=cy,
            sin_y=sy,
            half_w=hw,
            half_d=hd,
            base_y=base_y,
            eave_h=eave_h,
            apex_y=apex_y,
            min_x=cx - rx,
            max_x=cx + rx,
            min_z=cz - rz,
            max_z=cz + rz,
        )

    def contains(self, x: float, z: float, margin: float = 0.0) -> bool:
        if (
            x < self.min_x - margin
            or x > self.max_x + margin
            or z < self.min_z - margin
            or z > self.max_z + margin
        ):
            return False
        dx = x - self.cx
        dz = z - self.cz
        lx = self.cos_y * dx + self.sin_y * dz
        lz = -self.sin_y * dx + self.cos_y * dz
        return abs(lx) <= self.half_w + margin and abs(lz) <= self.half_d + margin

    def ray_intersect(self, ox: float, oz: float, dx: float, dz: float, max_t: float) -> float | None:
        """Return distance `t in [0, max_t]` along unit ray `(dx, dz)`, or `None`."""
        rx0 = min(ox, ox + dx * max_t)
        rx1 = max(ox, ox + dx * max_t)
        rz0 = min(oz, oz + dz * max_t)
        rz1 = max(oz, oz + dz * max_t)
        if rx1 < self.min_x or rx0 > self.max_x or rz1 < self.min_z or rz0 > self.max_z:
            return None

        rel_x = ox - self.cx
        rel_z = oz - self.cz
        lo_x = self.cos_y * rel_x + self.sin_y * rel_z
        lo_z = -self.sin_y * rel_x + self.cos_y * rel_z
        ld_x = self.cos_y * dx + self.sin_y * dz
        ld_z = -self.sin_y * dx + self.cos_y * dz

        t_min = 0.0
        t_max = max_t
        for lo, ld, half_ext in ((lo_x, ld_x, self.half_w), (lo_z, ld_z, self.half_d)):
            if abs(ld) < 1e-9:
                if abs(lo) > half_ext:
                    return None
            else:
                t1 = (-half_ext - lo) / ld
                t2 = (half_ext - lo) / ld
                if t1 > t2:
                    t1, t2 = t2, t1
                t_min = max(t_min, t1)
                t_max = min(t_max, t2)
                if t_min > t_max:
                    return None
        return t_min if 0.0 <= t_min <= max_t else None


@dataclass
class Prescription:
    """Actionable book-backed fix suggestion."""

    priority_loss: float
    target_id: str
    measured: str
    recommendation: str

    def format_line(self) -> str:
        return f"[{self.target_id}] -> [{self.measured}] -> [{self.recommendation}]"


def point_in_poly(x: float, z: float, poly: list[list[float]]) -> bool:
    """Ray-casting point-in-polygon check in `(x, z)`."""
    n = len(poly)
    if n < 3:
        return False
    inside = False
    j = n - 1
    for i in range(n):
        xi, zi = poly[i][0], poly[i][1]
        xj, zj = poly[j][0], poly[j][1]
        if ((zi > z) != (zj > z)) and (x < (xj - xi) * (z - zi) / ((zj - zi) + 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def poly_bbox(poly: list[list[float]]) -> tuple[float, float, float, float]:
    xs = [p[0] for p in poly]
    zs = [p[1] for p in poly]
    return min(xs), max(xs), min(zs), max(zs)


def uv_to_xz(uv: list[float], extent_m: list[float]) -> list[float]:
    return [(float(uv[0]) - 0.5) * float(extent_m[0]), (float(uv[1]) - 0.5) * float(extent_m[1])]


def point_to_seg_dist_sq(px: float, pz: float, ax: float, az: float, bx: float, bz: float) -> float:
    vx = bx - ax
    vz = bz - az
    wx = px - ax
    wz = pz - az
    seg_len_sq = vx * vx + vz * vz
    if seg_len_sq <= 1e-12:
        return wx * wx + wz * wz
    t = max(0.0, min(1.0, (wx * vx + wz * vz) / seg_len_sq))
    dx = px - (ax + t * vx)
    dz = pz - (az + t * vz)
    return dx * dx + dz * dz


def polyline_length(pts: list[list[float]]) -> float:
    return sum(
        math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
        for i in range(len(pts) - 1)
    )


def resample_polyline(
    pts: list[list[float]], ys: list[float] | None = None, step_m: float = 1.5
) -> list[tuple[float, float, float, float, float]]:
    """Return `(x, z, y, tx, tz)` stations spaced roughly every `step_m`."""
    if len(pts) < 2:
        return []
    y_vals = ys if ys and len(ys) == len(pts) else [0.0] * len(pts)
    cum = [0.0]
    for i in range(len(pts) - 1):
        cum.append(cum[-1] + math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]))
    total = cum[-1]
    if total < 1e-6:
        return []
    n_steps = max(2, int(math.ceil(total / step_m)) + 1)
    stations: list[tuple[float, float, float, float, float]] = []
    seg_idx = 0
    for k in range(n_steps):
        s = total * (k / (n_steps - 1))
        while seg_idx < len(pts) - 2 and cum[seg_idx + 1] < s:
            seg_idx += 1
        seg_len = max(1e-9, cum[seg_idx + 1] - cum[seg_idx])
        alpha = max(0.0, min(1.0, (s - cum[seg_idx]) / seg_len))
        x = pts[seg_idx][0] + alpha * (pts[seg_idx + 1][0] - pts[seg_idx][0])
        z = pts[seg_idx][1] + alpha * (pts[seg_idx + 1][1] - pts[seg_idx][1])
        y = y_vals[seg_idx] + alpha * (y_vals[seg_idx + 1] - y_vals[seg_idx])
        tx = (pts[seg_idx + 1][0] - pts[seg_idx][0]) / seg_len
        tz = (pts[seg_idx + 1][1] - pts[seg_idx][1]) / seg_len
        stations.append((x, z, y, tx, tz))
    return stations


def build_obbs(layout: dict[str, Any]) -> list[OBB2D]:
    obbs: list[OBB2D] = []
    for b in layout.get("buildings", []):
        base = float(b.get("base", 0.0))
        h = float(b.get("h", 6.0))
        obbs.append(
            OBB2D.from_box(
                obj_id=str(b.get("id", "B")),
                kind="building",
                rule_id=str(b.get("rule", "")),
                cx=float(b["c"][0]),
                cz=float(b["c"][1]),
                yaw_rad=float(b.get("yaw", 0.0)),
                w=float(b.get("w", 5.0)),
                d=float(b.get("d", 6.0)),
                base_y=base,
                eave_h=h,
                apex_y=base + h,
            )
        )
    for lm in layout.get("landmarks", []):
        lm_id = str(lm.get("id", "landmark"))
        parts = lm.get("parts") or []
        if parts:
            for pr in parts:
                p_base = float(pr.get("base", lm.get("base", 0.0)))
                p_h = float(pr.get("h", 8.0))
                p_apex = float(pr.get("apex_y", p_base + p_h))
                obbs.append(
                    OBB2D.from_box(
                        obj_id=str(pr.get("id", lm_id)),
                        kind="landmark",
                        rule_id=lm_id,
                        cx=float(pr["c"][0]),
                        cz=float(pr["c"][1]),
                        yaw_rad=float(pr.get("yaw", lm.get("yaw", 0.0))),
                        w=float(pr.get("w", 6.0)),
                        d=float(pr.get("d", 6.0)),
                        base_y=p_base,
                        eave_h=min(p_h, 16.0),
                        apex_y=p_apex,
                    )
                )
        else:
            base = float(lm.get("base", 0.0))
            h = float(lm.get("h", 12.0))
            apex = float(lm.get("apex_y", base + h))
            obbs.append(
                OBB2D.from_box(
                    obj_id=lm_id,
                    kind="landmark",
                    rule_id=lm_id,
                    cx=float(lm["c"][0]),
                    cz=float(lm["c"][1]),
                    yaw_rad=float(lm.get("yaw", 0.0)),
                    w=float(lm.get("w", 10.0)),
                    d=float(lm.get("d", 12.0)),
                    base_y=base,
                    eave_h=min(h, 16.0),
                    apex_y=apex,
                )
            )
    return obbs


def cast_side_wall(
    ox: float,
    oz: float,
    nx: float,
    nz: float,
    obbs: list[OBB2D],
    max_dist_m: float = 18.0,
) -> tuple[float, float] | None:
    """Cast a narrow 3-ray lateral fan (`-10°, 0°, +10°`) to find nearest wall `(dist, eave_h)`."""
    best_t: float | None = None
    best_h: float = 0.0
    for deg in (0.0, -10.0, 10.0):
        ang = math.radians(deg)
        ca, sa = math.cos(ang), math.sin(ang)
        rx = ca * nx - sa * nz
        rz = sa * nx + ca * nz
        for obb in obbs:
            t = obb.ray_intersect(ox, oz, rx, rz, max_dist_m)
            if t is not None and (best_t is None or t < best_t):
                best_t = t
                best_h = obb.eave_h
    if best_t is None:
        return None
    return best_t, best_h


def audit_street_enclosure(
    layout: dict[str, Any], obbs: list[OBB2D], prescriptions: list[Prescription]
) -> tuple[dict[str, Any], float]:
    """Metric 1: Ashihara D/H street enclosure distribution & frontage coverage (25 pts)."""
    water_polys = [w.get("poly", []) for w in layout.get("water", []) if w.get("poly")]
    street_reports: list[dict[str, Any]] = []
    disqualified_ids: list[str] = []
    weighted_cov_num = 0.0
    weighted_cov_den = 0.0
    all_dh_samples: list[float] = []

    for st in layout.get("streets", []):
        sid = str(st.get("id", "S"))
        kind = str(st.get("kind", "street"))
        width_m = float(st.get("width", 3.0))
        pts = st.get("pts", [])
        ys = st.get("y", [])
        length_m = polyline_length(pts)
        stations = resample_polyline(pts, ys, step_m=1.5)
        if not stations:
            continue

        dh_vals: list[float] = []
        d_vals: list[float] = []
        h_vals: list[float] = []
        frontage_hits = 0
        two_sided_hits = 0
        water_facing_hits = 0
        tight_limit_m = min(18.0, width_m * 0.5 + 7.5)

        for x, z, _y, tx, tz in stations:
            lx, lz = -tz, tx
            rx, rz = tz, -tx
            hit_l = cast_side_wall(x, z, lx, lz, obbs, 18.0)
            hit_r = cast_side_wall(x, z, rx, rz, obbs, 18.0)

            has_tight = (hit_l is not None and hit_l[0] <= tight_limit_m) or (
                hit_r is not None and hit_r[0] <= tight_limit_m
            )
            if has_tight:
                frontage_hits += 1

            if hit_l is not None and hit_r is not None:
                two_sided_hits += 1
                eff_d = max(width_m, hit_l[0] + hit_r[0])
                eff_h = max(1.5, 0.5 * (hit_l[1] + hit_r[1]))
                dh = eff_d / eff_h
                dh_vals.append(dh)
                d_vals.append(eff_d)
                h_vals.append(eff_h)
            elif hit_l is not None or hit_r is not None:
                hit_side = hit_l if hit_l is not None else hit_r
                assert hit_side is not None
                opp_nx, opp_nz = (rx, rz) if hit_l is not None else (lx, lz)
                on_water = any(
                    point_in_poly(x + opp_nx * probe_d, z + opp_nz * probe_d, wp)
                    for probe_d in (width_m * 0.5 + 2.0, width_m * 0.5 + 6.0)
                    for wp in water_polys
                )
                if on_water:
                    water_facing_hits += 1
                eff_d = max(width_m, hit_side[0] + max(width_m * 0.5 + 3.0, hit_side[0]))
                eff_h = max(1.5, hit_side[1])
                dh = eff_d / eff_h
                dh_vals.append(dh)
                d_vals.append(eff_d)
                h_vals.append(eff_h)

        n_st = len(stations)
        frontage_pct = round(100.0 * frontage_hits / n_st, 1)
        two_sided_pct = round(100.0 * two_sided_hits / n_st, 1)
        median_dh = round(statistics.median(dh_vals), 2) if dh_vals else None
        median_d = round(statistics.median(d_vals), 2) if d_vals else None
        median_h = round(statistics.median(h_vals), 2) if h_vals else None

        is_connector = kind in {"stair", "bridge"} and length_m < 26.0
        is_waterfront = water_facing_hits > 0.3 * n_st
        dh_limit = 4.0 if is_waterfront else 3.5

        disqualified_reasons: list[str] = []
        if not is_connector and length_m >= 12.0:
            weighted_cov_num += frontage_pct * length_m
            weighted_cov_den += length_m
            all_dh_samples.extend(dh_vals)
            if median_dh is None or median_dh > dh_limit:
                disqualified_reasons.append(
                    f"D/H={median_dh if median_dh is not None else '∞'}>{dh_limit:.1f} 丧失围合"
                )
            if frontage_pct < 35.0:
                disqualified_reasons.append(f"贴线率={frontage_pct:.1f}%<35%")

        if disqualified_reasons:
            disqualified_ids.append(sid)
            loss = min(10.0, 4.0 + length_m * 0.12)
            prescriptions.append(
                Prescription(
                    priority_loss=loss,
                    target_id=f"street:{sid}",
                    measured=(
                        f"中位 D/H={median_dh if median_dh is not None else '∞'}, "
                        f"贴线率={frontage_pct:.1f}% (长 {length_m:.1f}m)"
                    ),
                    recommendation=(
                        "按芦原义信《外部空间设计》D/H=0.6–2.0 与贴线率≥60% 要求，"
                        f"在 {sid} 两侧增设紧凑联排 row 规则（setback_m≤0.3, gap_m=[0,0.2]）或收窄路宽"
                    ),
                )
            )

        street_reports.append(
            {
                "id": sid,
                "kind": kind,
                "length_m": round(length_m, 1),
                "width_m": round(width_m, 2),
                "median_d_m": median_d,
                "median_h_m": median_h,
                "median_d_over_h": median_dh,
                "frontage_coverage_pct": frontage_pct,
                "two_sided_enclosure_pct": two_sided_pct,
                "waterfront": is_waterfront,
                "exempt_connector": is_connector,
                "status": "FAIL" if disqualified_reasons else "OK",
                "reasons": disqualified_reasons,
            }
        )

    city_median_dh = round(statistics.median(all_dh_samples), 2) if all_dh_samples else None
    mean_frontage_pct = round(weighted_cov_num / weighted_cov_den, 1) if weighted_cov_den > 0 else 0.0

    score = 25.0
    if city_median_dh is None:
        score -= 15.0
    elif city_median_dh > 3.5:
        score -= min(12.0, (city_median_dh - 2.0) * 5.0)
    elif city_median_dh > 2.2:
        score -= min(6.0, (city_median_dh - 2.2) * 4.0)
    elif city_median_dh < 0.35:
        score -= 4.0

    if mean_frontage_pct < 65.0:
        score -= min(12.0, (65.0 - mean_frontage_pct) * 0.25)
    score -= min(8.0, len(disqualified_ids) * 3.0)
    score = round(max(0.0, min(25.0, score)), 1)

    return (
        {
            "city_median_d_over_h": city_median_dh,
            "weighted_frontage_coverage_pct": mean_frontage_pct,
            "disqualified_street_ids": disqualified_ids,
            "streets": street_reports,
        },
        score,
    )


def audit_terrace_efficiency(
    spec: dict[str, Any],
    layout: dict[str, Any],
    obbs: list[OBB2D],
    prescriptions: list[Prescription],
) -> tuple[dict[str, Any], float]:
    """Metric 2: Caniggia pertinent-strip terrace efficiency & >72% bare-lawn alarm (20 pts)."""
    extent_m = layout.get("extent_m", [120.0, 120.0])
    terraces = layout.get("terraces", [])
    if not terraces:
        return ({"terraces": [], "lawn_alarm_ids": []}, 10.0)

    # Sort highest terrace first so overlapping lower terraces yield net walkable bench area.
    indexed_terraces = []
    for idx, t in enumerate(terraces):
        poly = t.get("poly", [])
        if len(poly) >= 3:
            indexed_terraces.append((float(t.get("y", 0.0)), idx, t, poly, poly_bbox(poly)))
    indexed_terraces.sort(key=lambda item: (item[0], item[1]), reverse=True)

    water_polys = [(w["poly"], poly_bbox(w["poly"])) for w in layout.get("water", []) if w.get("poly")]
    open_zones: list[tuple[str, list[list[float]], tuple[float, float, float, float]]] = []
    for nb in spec.get("no_build_zones", []):
        kind = str(nb.get("kind", ""))
        if kind in {"plaza", "garden", "foreground_void"} and nb.get("polygon_uv"):
            wpoly = [uv_to_xz(uv, extent_m) for uv in nb["polygon_uv"]]
            open_zones.append((kind, wpoly, poly_bbox(wpoly)))

    orchard_polys: list[tuple[list[list[float]], tuple[float, float, float, float]]] = []
    for veg in spec.get("vegetation", []):
        if veg.get("polygon_uv") and int(veg.get("count", 0)) >= 20:
            vpoly = [uv_to_xz(uv, extent_m) for uv in veg["polygon_uv"]]
            orchard_polys.append((vpoly, poly_bbox(vpoly)))

    # Prebuild street segments with pertinent kerb margin (+0.6m each side).
    street_segs: list[tuple[float, float, float, float, float, float, float, float, float, float]] = []
    for st in layout.get("streets", []):
        pts = st.get("pts", [])
        ys = st.get("y", [])
        half_r = float(st.get("width", 3.0)) * 0.5 + 0.6
        r_sq = half_r * half_r
        for i in range(len(pts) - 1):
            ax, az = pts[i][0], pts[i][1]
            bx, bz = pts[i + 1][0], pts[i + 1][1]
            sy = ys[i] if i < len(ys) else 0.0
            street_segs.append(
                (
                    ax,
                    az,
                    bx,
                    bz,
                    sy,
                    r_sq,
                    min(ax, bx) - half_r,
                    max(ax, bx) + half_r,
                    min(az, bz) - half_r,
                    max(az, bz) + half_r,
                )
            )

    stats_by_id: dict[str, dict[str, int]] = {
        str(t["id"]): {"total": 0, "built": 0, "street": 0, "water": 0, "designated_open": 0}
        for _, _, t, _, _ in indexed_terraces
    }

    step = 1.0
    half_w, half_d = float(extent_m[0]) * 0.5, float(extent_m[1]) * 0.5
    nx = max(1, int(math.ceil(extent_m[0] / step)))
    nz = max(1, int(math.ceil(extent_m[1] / step)))

    for ix in range(nx):
        x = -half_w + (ix + 0.5) * step
        for iz in range(nz):
            z = -half_d + (iz + 0.5) * step
            owner_id: str | None = None
            owner_y = 0.0
            for ty, _idx, t, poly, (bx0, bx1, bz0, bz1) in indexed_terraces:
                if bx0 <= x <= bx1 and bz0 <= z <= bz1 and point_in_poly(x, z, poly):
                    owner_id = str(t["id"])
                    owner_y = ty
                    break
            if owner_id is None:
                continue

            rec = stats_by_id[owner_id]
            rec["total"] += 1

            if any(
                bx0 <= x <= bx1 and bz0 <= z <= bz1 and point_in_poly(x, z, wp)
                for wp, (bx0, bx1, bz0, bz1) in water_polys
            ):
                rec["water"] += 1
                continue

            if any(obb.contains(x, z, margin=0.15) for obb in obbs):
                rec["built"] += 1
                continue

            on_street = False
            for ax, az, bx, bz, sy, r_sq, sx0, sx1, sz0, sz1 in street_segs:
                if sx0 <= x <= sx1 and sz0 <= z <= sz1 and abs(sy - owner_y) <= 3.5:
                    if point_to_seg_dist_sq(x, z, ax, az, bx, bz) <= r_sq:
                        on_street = True
                        break
            if on_street:
                rec["street"] += 1
                continue

            if any(
                bx0 <= x <= bx1 and bz0 <= z <= bz1 and point_in_poly(x, z, zp)
                for _k, zp, (bx0, bx1, bz0, bz1) in open_zones
            ):
                rec["designated_open"] += 1

    terrace_reports: list[dict[str, Any]] = []
    alarm_ids: list[str] = []
    orchard_keywords = ("果园", "orchard", "garden", "花园", "广场", "plaza", "parvis", "坡脚")

    for t in terraces:
        tid = str(t.get("id", "T"))
        label = str(t.get("label", tid))
        ty = float(t.get("y", 0.0))
        rec = stats_by_id.get(tid, {"total": 0, "built": 0, "street": 0, "water": 0, "designated_open": 0})
        net_area = float(rec["total"]) * (step * step)
        if net_area < 1.0:
            continue

        built_pct = round(100.0 * rec["built"] / rec["total"], 1)
        street_pct = round(100.0 * rec["street"] / rec["total"], 1)
        water_pct = round(100.0 * rec["water"] / rec["total"], 1)
        desig_open_pct = round(100.0 * rec["designated_open"] / rec["total"], 1)
        active_pct = round(built_pct + street_pct + water_pct, 1)
        bare_void_pct = round(max(0.0, 100.0 - active_pct), 1)

        # Check whether this terrace is genuinely an orchard/plaza foreground datum.
        poly = t.get("poly", [])
        cx = sum(p[0] for p in poly) / max(1, len(poly))
        cz = sum(p[1] for p in poly) / max(1, len(poly))
        in_orchard_band = ty <= 0.5 and any(
            bx0 <= cx <= bx1 and bz0 <= cz <= bz1 and point_in_poly(cx, cz, vp)
            for vp, (bx0, bx1, bz0, bz1) in orchard_polys
        )
        label_lower = label.lower()
        is_exempt_open = (
            any(kw in label_lower for kw in orchard_keywords)
            or desig_open_pct >= 45.0
            or in_orchard_band
        )
        # Note: if label is just a generic ID like "T0" with no orchard/plaza design, do NOT exempt!
        if label == tid and desig_open_pct < 45.0 and not in_orchard_band:
            is_exempt_open = False

        is_alarm = (not is_exempt_open) and net_area >= 80.0 and bare_void_pct > 72.0
        if is_alarm:
            alarm_ids.append(tid)
            excess = bare_void_pct - 72.0
            prescriptions.append(
                Prescription(
                    priority_loss=min(12.0, 5.0 + excess * 0.25),
                    target_id=f"terrace:{tid}",
                    measured=(
                        f"空地率={bare_void_pct:.1f}%>72% "
                        f"(建筑 {built_pct:.1f}% + 街道 {street_pct:.1f}%, 净面积 {net_area:.0f}m²)"
                    ),
                    recommendation=(
                        "触发 Caniggia/Alexander 缓坡大草坪化警报！请收紧台地进深至 14–22m "
                        "（1巷+1~2进深排房），或增补顺等高线街道与联排建筑使空地率 ≤72%"
                    ),
                )
            )

        terrace_reports.append(
            {
                "id": tid,
                "label": label,
                "elevation_m": round(ty, 2),
                "net_area_m2": round(net_area, 1),
                "building_pct": built_pct,
                "street_pct": street_pct,
                "built_plus_street_pct": round(built_pct + street_pct, 1),
                "bare_open_pct": bare_void_pct,
                "designated_open_pct": desig_open_pct,
                "exempt_orchard_or_plaza": is_exempt_open,
                "status": "ALARM_LAWN_SPRAWL" if is_alarm else "OK",
            }
        )

    score = 20.0
    for tr in terrace_reports:
        if tr["status"] == "ALARM_LAWN_SPRAWL":
            score -= min(8.0, 4.0 + (tr["bare_open_pct"] - 72.0) * 0.2)
    score = round(max(0.0, min(20.0, score)), 1)

    return (
        {
            "lawn_alarm_terrace_ids": alarm_ids,
            "terraces": terrace_reports,
        },
        score,
    )


def audit_landmark_angles(
    layout: dict[str, Any], prescriptions: list[Prescription]
) -> tuple[dict[str, Any], float]:
    """Metric 3: Ashihara 18°-27° primary landmark elevation angle & height dominance (15 pts)."""
    landmarks = layout.get("landmarks", [])
    if not landmarks:
        prescriptions.append(
            Prescription(
                priority_loss=10.0,
                target_id="landmarks",
                measured="主地标数量=0",
                recommendation="按 Ching/Rossi 首要元素法则增设至少 1 座多部件主地标（仰角 18°–27° 统领天际线）",
            )
        )
        return ({"primary_landmark": None}, 2.0)

    def lm_apex(lm: dict[str, Any]) -> float:
        if "apex_y" in lm:
            return float(lm["apex_y"])
        if lm.get("parts"):
            return max(float(p.get("apex_y", float(p.get("base", 0.0)) + float(p.get("h", 0.0)))) for p in lm["parts"])
        return float(lm.get("base", 0.0)) + float(lm.get("h", 12.0))

    primary = max(landmarks, key=lm_apex)
    lm_id = str(primary.get("id", "landmark"))
    apex_y = lm_apex(primary)
    base_y = float(primary.get("base", 0.0))
    lm_h = max(1.0, apex_y - base_y)
    lx, lz = float(primary["c"][0]), float(primary["c"][1])
    if primary.get("parts"):
        top_part = max(
            primary["parts"],
            key=lambda p: float(p.get("apex_y", float(p.get("base", base_y)) + float(p.get("h", 0.0)))),
        )
        lx, lz = float(top_part["c"][0]), float(top_part["c"][1])

    house_hs = [float(b.get("h", 6.0)) for b in layout.get("buildings", [])]
    median_house_h = statistics.median(house_hs) if house_hs else 6.0
    dominance_ratio = round(lm_h / max(1.0, median_house_h), 2)
    part_count = len(primary.get("parts") or [])

    cam = layout.get("camera", {})
    cam_elev_deg: float | None = None
    cam_dh: float | None = None
    if cam.get("eye"):
        ex, ey, ez = float(cam["eye"][0]), float(cam["eye"][1]), float(cam["eye"][2])
        hdist = max(0.5, math.hypot(lx - ex, lz - ez))
        dy = apex_y - ey
        cam_elev_deg = round(math.degrees(math.atan2(dy, hdist)), 1)
        cam_dh = round(hdist / max(1.0, dy), 2) if dy > 0.5 else None

    wps = (layout.get("walk") or {}).get("waypoints") or []
    walk_samples: list[dict[str, Any]] = []
    if wps:
        sample_specs = [
            ("walk_0_start", 0),
            ("walk_1_approach", max(0, int((len(wps) - 1) * 0.35))),
            ("walk_2_mid", max(0, int((len(wps) - 1) * 0.70))),
            ("walk_3_parvis", len(wps) - 1),
        ]
        for tag, idx in sample_specs:
            wp = wps[idx]
            wx, wy, wz = float(wp["x"]), float(wp["y"]) + 1.55, float(wp["z"])
            hdist = max(0.5, math.hypot(lx - wx, lz - wz))
            dy = apex_y - wy
            elev = round(math.degrees(math.atan2(dy, hdist)), 1)
            dh = round(hdist / max(1.0, dy), 2) if dy > 0.5 else None
            walk_samples.append(
                {
                    "node": tag,
                    "street": wp.get("street", ""),
                    "horiz_dist_m": round(hdist, 1),
                    "elevation_deg": elev,
                    "effective_d_over_h": dh,
                }
            )

    parvis_elev = walk_samples[-1]["elevation_deg"] if walk_samples else None
    score = 15.0

    if dominance_ratio < 1.8:
        score -= 4.0
        prescriptions.append(
            Prescription(
                priority_loss=5.5,
                target_id=f"landmark:{lm_id}",
                measured=f"地标/民居高差统领比={dominance_ratio:.2f}x (<1.8x)",
                recommendation=(
                    "按 Ching 体量层级与芦原义信仰角法则，拔高主地标钟塔/主殿高度或压低周边普通民居至 2–3 层"
                ),
            )
        )
    if part_count == 0:
        score -= 2.5

    if cam_elev_deg is not None and not (11.0 <= cam_elev_deg <= 32.0):
        score -= 3.5
        prescriptions.append(
            Prescription(
                priority_loss=4.5,
                target_id=f"camera->{lm_id}",
                measured=f"原画相机仰角={cam_elev_deg:.1f}° (D/H={cam_dh})",
                recommendation=(
                    "按芦原义信 18°(D/H=3) 群体统领仰角法则，校准相机视点高程与地标高度使仰角落在 14°–28°"
                ),
            )
        )

    if parvis_elev is not None and not (16.0 <= parvis_elev <= 52.0):
        score -= 4.0
        prescriptions.append(
            Prescription(
                priority_loss=5.0,
                target_id=f"walk_3->{lm_id}",
                measured=f"终点仰角={parvis_elev:.1f}°",
                recommendation=(
                    "按芦原义信 18°–27°(D/H=2..3) 纪念性整体仰角与 Sitte 偏心前广场法则，"
                    "调整终点广场与主地标距离至 1.0–3.0 倍地标高度"
                ),
            )
        )

    score = round(max(0.0, min(15.0, score)), 1)
    return (
        {
            "primary_landmark_id": lm_id,
            "apex_y_m": round(apex_y, 2),
            "base_y_m": round(base_y, 2),
            "monument_height_m": round(lm_h, 2),
            "part_count": part_count,
            "median_house_eave_h_m": round(median_house_h, 2),
            "height_dominance_ratio": dominance_ratio,
            "painter_camera_elevation_deg": cam_elev_deg,
            "painter_camera_d_over_h": cam_dh,
            "walk_elevation_profile": walk_samples,
        },
        score,
    )


def audit_bay_and_party_walls(
    spec: dict[str, Any],
    layout: dict[str, Any],
    prescriptions: list[Prescription],
) -> tuple[dict[str, Any], float]:
    """Metric 4: Ashihara/Jacobs W/D bay ratio, doorway cadence & party-wall gap (20 pts)."""
    buildings = layout.get("buildings", [])
    if not buildings:
        return ({"total_buildings": 0, "row_rules": []}, 0.0)

    streets_by_id = {str(s["id"]): s for s in layout.get("streets", [])}
    rules_by_id = {str(r["id"]): r for r in spec.get("building_rules", [])}
    by_rule: dict[str, list[dict[str, Any]]] = {}
    for b in buildings:
        by_rule.setdefault(str(b.get("rule", "")), []).append(b)

    row_bldg_count = 0
    all_gaps: list[float] = []
    all_w_over_d: list[float] = []
    max_height_step = 0.0
    rule_reports: list[dict[str, Any]] = []

    for rid, b_list in sorted(by_rule.items()):
        rspec = rules_by_id.get(rid, {})
        rtype = str(rspec.get("rule", "row" if rspec.get("along") else "cluster"))
        if rtype != "row":
            continue
        row_bldg_count += len(b_list)
        along_id = str(rspec.get("along", ""))
        st = streets_by_id.get(along_id)
        st_width = float(st.get("width", 3.0)) if st else 3.0
        setback = float(rspec.get("setback_m", 0.0))
        eff_d = max(2.0, st_width + 2.0 * setback)

        bays = [float(b.get("w", 5.0)) for b in b_list]
        mean_w = statistics.mean(bays)
        w_over_d = round(mean_w / eff_d, 2)
        all_w_over_d.append(w_over_d)

        # Project buildings onto street polyline & split left/right side to measure true party-wall gaps.
        side_groups: dict[int, list[tuple[float, dict[str, Any]]]] = {-1: [], 1: []}
        pts = st.get("pts", []) if st else []
        if len(pts) >= 2:
            cum = [0.0]
            for i in range(len(pts) - 1):
                cum.append(cum[-1] + math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]))
            for b in b_list:
                bx, bz = float(b["c"][0]), float(b["c"][1])
                best_d2 = float("inf")
                best_s = 0.0
                best_side = 1
                for i in range(len(pts) - 1):
                    ax, az = pts[i][0], pts[i][1]
                    qx, qz = pts[i + 1][0], pts[i + 1][1]
                    vx, vz = qx - ax, qz - az
                    seg_l2 = vx * vx + vz * vz
                    if seg_l2 <= 1e-12:
                        continue
                    t = max(0.0, min(1.0, ((bx - ax) * vx + (bz - az) * vz) / seg_l2))
                    px, pz = ax + t * vx, az + t * vz
                    d2 = (bx - px) ** 2 + (bz - pz) ** 2
                    if d2 < best_d2:
                        best_d2 = d2
                        best_s = cum[i] + t * math.sqrt(seg_l2)
                        cross = vx * (bz - az) - vz * (bx - ax)
                        best_side = 1 if cross >= 0.0 else -1
                side_groups[best_side].append((best_s, b))

        rule_gaps: list[float] = []
        for s_items in side_groups.values():
            s_items.sort(key=lambda item: item[0])
            for i in range(len(s_items) - 1):
                s0, b0 = s_items[i]
                s1, b1 = s_items[i + 1]
                ds = s1 - s0
                mean_pair_w = 0.5 * (float(b0.get("w", 5.0)) + float(b1.get("w", 5.0)))
                # Ignore cross-street breaks wider than 2.2 bays when measuring party-wall gap.
                if ds <= mean_pair_w * 2.2:
                    gap = max(0.0, ds - mean_pair_w)
                    rule_gaps.append(gap)
                    all_gaps.append(gap)
                    h_step = abs(float(b1.get("h", 6.0)) - float(b0.get("h", 6.0)))
                    max_height_step = max(max_height_step, h_step)

        med_gap = round(statistics.median(rule_gaps), 2) if rule_gaps else 0.0
        party_wall_pct = (
            round(100.0 * sum(1 for g in rule_gaps if g <= 0.35) / len(rule_gaps), 1)
            if rule_gaps
            else 100.0
        )
        doors_per_100m = round(100.0 / max(2.5, mean_w + med_gap), 1)

        if rule_gaps and med_gap > 0.6:
            prescriptions.append(
                Prescription(
                    priority_loss=6.0,
                    target_id=f"rule:{rid}(along {along_id})",
                    measured=f"相邻山墙中位间距 gap={med_gap:.2f}m, 共用山墙率={party_wall_pct:.1f}%",
                    recommendation=(
                        "按 Rowe/Nolli 连续街墙与 Jacobs 紧凑界面法则，"
                        f"将 {rid} 的 gap_m 收紧至 [0.0, 0.20]、gap_prob=0.0 实现共用山墙联排"
                    ),
                )
            )
        if eff_d >= 5.5 and w_over_d > 1.15:
            prescriptions.append(
                Prescription(
                    priority_loss=4.5,
                    target_id=f"rule:{rid}",
                    measured=f"立面开间比 W/D={w_over_d:.2f}>1.0 (均宽 W={mean_w:.1f}m, 街宽 D={eff_d:.1f}m)",
                    recommendation=(
                        "按芦原义信《街道的美学》W/D≤1.0 街道节奏定律，将 bay_m 切分为 [4.2, 5.8]m 窄开间"
                    ),
                )
            )

        rule_reports.append(
            {
                "rule_id": rid,
                "along_street": along_id,
                "building_count": len(b_list),
                "mean_bay_w_m": round(mean_w, 2),
                "effective_street_d_m": round(eff_d, 2),
                "w_over_d": w_over_d,
                "median_gap_m": med_gap,
                "party_wall_continuity_pct": party_wall_pct,
                "est_doorways_per_100m_side": doors_per_100m,
            }
        )

    total_b = len(buildings)
    row_share_pct = round(100.0 * row_bldg_count / total_b, 1)
    city_med_gap = round(statistics.median(all_gaps), 2) if all_gaps else 0.0
    city_party_pct = (
        round(100.0 * sum(1 for g in all_gaps if g <= 0.35) / len(all_gaps), 1)
        if all_gaps
        else (100.0 if row_bldg_count > 0 else 0.0)
    )
    all_ws = [float(b.get("w", 5.0)) for b in buildings]
    mean_city_w = round(statistics.mean(all_ws), 2)

    if row_share_pct < 60.0:
        prescriptions.append(
            Prescription(
                priority_loss=7.0,
                target_id="building_rules",
                measured=f"顺街联排 row 占比仅 {row_share_pct:.1f}% (散点 cluster 占比过高)",
                recommendation=(
                    "按芦原义信 P/N 空间与 Caniggia 顺边肌理法则，将散落 cluster 改为沿街切线的 row 连续联排"
                ),
            )
        )

    score = 20.0
    if row_share_pct < 75.0:
        score -= min(8.0, (75.0 - row_share_pct) * 0.16)
    if city_party_pct < 80.0:
        score -= min(7.0, (80.0 - city_party_pct) * 0.12)
    if max_height_step > 4.0:
        score -= 2.5
    score = round(max(0.0, min(20.0, score)), 1)

    return (
        {
            "total_buildings": total_b,
            "row_building_share_pct": row_share_pct,
            "mean_bay_w_m": mean_city_w,
            "median_party_wall_gap_m": city_med_gap,
            "party_wall_continuity_pct": city_party_pct,
            "max_adjacent_eave_step_m": round(max_height_step, 2),
            "row_rules": rule_reports,
        },
        score,
    )


def audit_cullen_deflection(
    spec: dict[str, Any],
    layout: dict[str, Any],
    prescriptions: list[Prescription],
) -> tuple[dict[str, Any], float]:
    """Metric 5: Cullen deflection, dead-end count & >60m straight-run check (20 pts)."""
    extent_m = layout.get("extent_m", [120.0, 120.0])
    spec_streets = spec.get("streets", [])
    layout_streets = {str(s["id"]): s for s in layout.get("streets", [])}
    snap_tol_m = max(2.8, 0.03 * max(float(extent_m[0]), float(extent_m[1])))

    # Convert spec street vertices to world (x, z) so vertex angles aren't smoothed by 0.5m resampling.
    polylines: list[tuple[str, str, list[list[float]]]] = []
    for s in spec_streets:
        sid = str(s.get("id", "S"))
        kind = str(s.get("kind", "street"))
        if s.get("points_uv"):
            pts = [uv_to_xz(uv, extent_m) for uv in s["points_uv"]]
        elif sid in layout_streets:
            pts = layout_streets[sid].get("pts", [])
        else:
            pts = []
        if len(pts) >= 2:
            polylines.append((sid, kind, pts))

    # Measure straight runs (heading drift < 8°) & vertex deflection angles.
    over_60m_streets: list[dict[str, Any]] = []
    over_45m_streets: list[dict[str, Any]] = []
    street_vertex_turns: list[float] = []
    max_straight_overall = 0.0

    for sid, kind, pts in polylines:
        seg_headings: list[float] = []
        seg_lens: list[float] = []
        for i in range(len(pts) - 1):
            dx = pts[i + 1][0] - pts[i][0]
            dz = pts[i + 1][1] - pts[i][1]
            seg_len = math.hypot(dx, dz)
            if seg_len > 0.2:
                seg_headings.append(math.degrees(math.atan2(dz, dx)))
                seg_lens.append(seg_len)
        if not seg_lens:
            continue

        run_len = seg_lens[0]
        anchor_h = seg_headings[0]
        best_run = run_len
        for i in range(1, len(seg_lens)):
            diff = abs((seg_headings[i] - anchor_h + 180.0) % 360.0 - 180.0)
            turn = abs((seg_headings[i] - seg_headings[i - 1] + 180.0) % 360.0 - 180.0)
            street_vertex_turns.append(turn)
            if diff < 8.0:
                run_len += seg_lens[i]
            else:
                best_run = max(best_run, run_len)
                run_len = seg_lens[i]
                anchor_h = seg_headings[i]
        best_run = max(best_run, run_len)
        max_straight_overall = max(max_straight_overall, best_run)

        if best_run > 60.0:
            over_60m_streets.append({"id": sid, "kind": kind, "straight_m": round(best_run, 1)})
            prescriptions.append(
                Prescription(
                    priority_loss=6.5,
                    target_id=f"street:{sid}",
                    measured=f"零偏转死直路段长={best_run:.1f}m (>60m 红线)",
                    recommendation=(
                        "按戈登·卡伦《简明城镇景观设计》Deflection(偏转)法则，"
                        f"在 {sid} 每 25–40m 插入 12°–28° 折点并用远端山墙/塔楼作对景收口"
                    ),
                )
            )
        elif best_run > 45.0:
            over_45m_streets.append({"id": sid, "kind": kind, "straight_m": round(best_run, 1)})

    # Also detect collinear chains across consecutive street IDs along the walk route!
    wps = (layout.get("walk") or {}).get("waypoints") or []
    walk_turns: list[float] = []
    max_walk_straight_m = 0.0
    if len(wps) >= 3:
        # Subsample waypoints at ~6m spacing for meaningful pedestrian heading change.
        sampled_wp = [wps[0]]
        for wp in wps[1:]:
            if math.hypot(wp["x"] - sampled_wp[-1]["x"], wp["z"] - sampled_wp[-1]["z"]) >= 6.0:
                sampled_wp.append(wp)
        if sampled_wp[-1] is not wps[-1] and math.hypot(
            wps[-1]["x"] - sampled_wp[-1]["x"], wps[-1]["z"] - sampled_wp[-1]["z"]
        ) > 1.5:
            sampled_wp.append(wps[-1])

        w_headings: list[float] = []
        w_lens: list[float] = []
        for i in range(len(sampled_wp) - 1):
            dx = sampled_wp[i + 1]["x"] - sampled_wp[i]["x"]
            dz = sampled_wp[i + 1]["z"] - sampled_wp[i]["z"]
            sl = math.hypot(dx, dz)
            if sl > 0.5:
                w_headings.append(math.degrees(math.atan2(dz, dx)))
                w_lens.append(sl)
        if w_lens:
            cur_run = w_lens[0]
            ref_h = w_headings[0]
            max_walk_straight_m = cur_run
            for i in range(1, len(w_lens)):
                turn = abs((w_headings[i] - w_headings[i - 1] + 180.0) % 360.0 - 180.0)
                walk_turns.append(turn)
                drift = abs((w_headings[i] - ref_h + 180.0) % 360.0 - 180.0)
                if drift < 8.0:
                    cur_run += w_lens[i]
                else:
                    max_walk_straight_m = max(max_walk_straight_m, cur_run)
                    cur_run = w_lens[i]
                    ref_h = w_headings[i]
            max_walk_straight_m = max(max_walk_straight_m, cur_run)

    if max_walk_straight_m > 60.0 and not over_60m_streets:
        prescriptions.append(
            Prescription(
                priority_loss=6.0,
                target_id="walk_route",
                measured=f"漫游轴线连续死直长度={max_walk_straight_m:.1f}m (>60m)",
                recommendation=(
                    "按 Cullen 步移景异(Serial Vision)法则，错开上下台地街道/台阶轴线（偏转 12°–28°），"
                    "禁止多段街道共线贯通成一眼望穿的死直跑道"
                ),
            )
        )

    # Connectivity & Dead-End check (handling both vertex junctions and T-junctions onto interior segments).
    n_st = len(polylines)
    adj: dict[int, set[int]] = {i: set() for i in range(n_st)}
    dead_ends: list[dict[str, Any]] = []
    start_xz = uv_to_xz(spec["walk"]["start_uv"], extent_m) if spec.get("walk", {}).get("start_uv") else None
    lm_centers = [[float(lm["c"][0]), float(lm["c"][1])] for lm in layout.get("landmarks", [])]

    for i, (sid, _kind, pts) in enumerate(polylines):
        for end_idx, ep in ((0, pts[0]), (len(pts) - 1, pts[-1])):
            connected_other = False
            for j, (_osid, _okind, opts) in enumerate(polylines):
                if i == j:
                    continue
                for k in range(len(opts) - 1):
                    if point_to_seg_dist_sq(ep[0], ep[1], opts[k][0], opts[k][1], opts[k + 1][0], opts[k + 1][1]) <= snap_tol_m**2:
                        connected_other = True
                        adj[i].add(j)
                        adj[j].add(i)
                        break
            if not connected_other:
                is_start = start_xz is not None and math.hypot(ep[0] - start_xz[0], ep[1] - start_xz[1]) <= snap_tol_m * 1.8
                is_landmark_goal = any(math.hypot(ep[0] - lc[0], ep[1] - lc[1]) <= 18.0 for lc in lm_centers)
                dead_ends.append(
                    {
                        "street_id": sid,
                        "end": "start" if end_idx == 0 else "end",
                        "xz": [round(ep[0], 1), round(ep[1], 1)],
                        "exempt_portal_or_goal": bool(is_start or is_landmark_goal),
                    }
                )

    # Also connect crossing interior segments for component counting.
    for i in range(n_st):
        for j in range(i + 1, n_st):
            if j in adj[i]:
                continue
            pts_i = polylines[i][2]
            pts_j = polylines[j][2]
            if any(
                point_to_seg_dist_sq(p[0], p[1], pts_j[k][0], pts_j[k][1], pts_j[k + 1][0], pts_j[k + 1][1]) <= snap_tol_m**2
                for p in pts_i
                for k in range(len(pts_j) - 1)
            ):
                adj[i].add(j)
                adj[j].add(i)

    visited: set[int] = set()
    components = 0
    for i in range(n_st):
        if i not in visited:
            components += 1
            stack = [i]
            visited.add(i)
            while stack:
                cur = stack.pop()
                for nxt in adj[cur]:
                    if nxt not in visited:
                        visited.add(nxt)
                        stack.append(nxt)

    true_dead_ends = [d for d in dead_ends if not d["exempt_portal_or_goal"]]
    walk_len_m = float((layout.get("walk") or {}).get("length_m", 0.0))
    mean_walk_turn = round(statistics.mean(walk_turns), 1) if walk_turns else 0.0
    serial_events = sum(1 for t in walk_turns if t >= 12.0)
    deflection_per_25m = round(sum(walk_turns) / max(1.0, walk_len_m / 25.0), 1) if walk_len_m > 0 else 0.0

    if components > 1:
        prescriptions.append(
            Prescription(
                priority_loss=8.0,
                target_id="streets_graph",
                measured=f"路网分裂为 {components} 个孤立连通分量",
                recommendation="按 Kevin Lynch 路径连续性法则，用台阶或横巷连通孤立街段（端点间距 <0.03 UV）",
            )
        )
    if len(true_dead_ends) > 3:
        dead_list = ", ".join(f"{d['street_id']}({d['end']})" for d in true_dead_ends[:4])
        prescriptions.append(
            Prescription(
                priority_loss=min(5.0, (len(true_dead_ends) - 2) * 1.2),
                target_id="streets_dead_ends",
                measured=f"非门户断头路端点={len(true_dead_ends)} 处 ({dead_list})",
                recommendation="按 Lynch/Jacobs 街区渗透性法则，将过长断头支巷用短阶或环巷闭合回主街网",
            )
        )

    score = 20.0
    if components > 1:
        score -= min(8.0, (components - 1) * 5.0)
    if over_60m_streets or max_walk_straight_m > 60.0:
        score -= min(7.0, 4.0 + len(over_60m_streets) * 2.0)
    elif over_45m_streets or max_walk_straight_m > 45.0:
        score -= 2.0
    if len(true_dead_ends) > 3:
        score -= min(5.0, (len(true_dead_ends) - 3) * 1.2)
    if walk_len_m > 30.0 and serial_events == 0:
        score -= 4.0
        prescriptions.append(
            Prescription(
                priority_loss=4.8,
                target_id="walk_route",
                measured=f"漫游全程 {walk_len_m:.1f}m 偏转事件=0 次 (均偏转 {deflection_per_25m:.1f}°/25m)",
                recommendation="按 Cullen 序列场景法则，在漫游路线中加入至少 2 处 12°–28° 街角折转或咽喉收口",
            )
        )

    score = round(max(0.0, min(20.0, score)), 1)
    return (
        {
            "connected_components": components,
            "total_dead_end_endpoints": len(dead_ends),
            "unexcused_dead_end_count": len(true_dead_ends),
            "unexcused_dead_ends": true_dead_ends,
            "max_single_street_straight_m": round(max_straight_overall, 1),
            "max_walk_collinear_straight_m": round(max_walk_straight_m, 1),
            "streets_over_60m_straight": over_60m_streets,
            "streets_45_to_60m_straight": over_45m_streets,
            "walk_length_m": round(walk_len_m, 1),
            "walk_serial_turn_events": serial_events,
            "walk_mean_turn_deg": mean_walk_turn,
            "walk_deflection_deg_per_25m": deflection_per_25m,
        },
        score,
    )


def grade_for_score(total_score: float) -> str:
    if total_score >= 85.0:
        return "A (经典城镇肌理)"
    if total_score >= 70.0:
        return "B (空间合格，局部可精修)"
    if total_score >= 55.0:
        return "C (围合或肌理退化，需按处方自修)"
    return "D (孤立积木/大草坪退化，不予通过)"


def run_audit(city_dir: Path) -> dict[str, Any]:
    spec_path = city_dir / "spec.json"
    layout_path = city_dir / "build" / "layout.json"
    if not spec_path.exists():
        raise FileNotFoundError(f"Missing spec.json: {spec_path}")
    if not layout_path.exists():
        raise FileNotFoundError(f"Missing compiled layout.json: {layout_path}")

    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    layout = json.loads(layout_path.read_text(encoding="utf-8"))
    obbs = build_obbs(layout)
    prescriptions: list[Prescription] = []

    m1, s1 = audit_street_enclosure(layout, obbs, prescriptions)
    m2, s2 = audit_terrace_efficiency(spec, layout, obbs, prescriptions)
    m3, s3 = audit_landmark_angles(layout, prescriptions)
    m4, s4 = audit_bay_and_party_walls(spec, layout, prescriptions)
    m5, s5 = audit_cullen_deflection(spec, layout, prescriptions)

    total_score = round(s1 + s2 + s3 + s4 + s5, 1)
    prescriptions.sort(key=lambda p: p.priority_loss, reverse=True)
    top3 = [p.format_line() for p in prescriptions[:3]]

    return {
        "schema": "architect-audit-1",
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "city": city_dir.name,
        "sources": [
            "芦原义信《外部空间设计》(Exterior Design in Architecture)",
            "芦原义信《街道的美学》(The Aesthetic Townscape)",
            "Allan B. Jacobs《伟大的街道》(Great Streets)",
            "Gordon Cullen《简明城镇景观设计》(The Concise Townscape)",
        ],
        "health_score": {
            "total": total_score,
            "max": 100.0,
            "grade": grade_for_score(total_score),
            "breakdown": {
                "1_ashihara_dh_enclosure_25": s1,
                "2_caniggia_terrace_efficiency_20": s2,
                "3_ashihara_landmark_elevation_15": s3,
                "4_jacobs_wd_party_wall_20": s4,
                "5_cullen_deflection_connectivity_20": s5,
            },
        },
        "top_3_prescriptions": top3,
        "metrics": {
            "1_ashihara_street_enclosure": m1,
            "2_caniggia_terrace_efficiency": m2,
            "3_ashihara_landmark_elevation": m3,
            "4_ashihara_jacobs_wd_party_wall": m4,
            "5_cullen_serial_vision_deflection": m5,
        },
    }


def format_chinese_report(res: dict[str, Any]) -> str:
    hs = res["health_score"]
    bd = hs["breakdown"]
    m1 = res["metrics"]["1_ashihara_street_enclosure"]
    m2 = res["metrics"]["2_caniggia_terrace_efficiency"]
    m3 = res["metrics"]["3_ashihara_landmark_elevation"]
    m4 = res["metrics"]["4_ashihara_jacobs_wd_party_wall"]
    m5 = res["metrics"]["5_cullen_serial_vision_deflection"]

    lines = [
        f"=== 建筑师中间层定量审计报告：{res['city']} ===",
        f"综合建筑学健康度：{hs['total']:.1f} / 100.0  [{hs['grade']}]",
        (
            f"分项得分：D/H围合 {bd['1_ashihara_dh_enclosure_25']:.1f}/25 | "
            f"台地效率 {bd['2_caniggia_terrace_efficiency_20']:.1f}/20 | "
            f"地标仰角 {bd['3_ashihara_landmark_elevation_15']:.1f}/15 | "
            f"W/D山墙 {bd['4_jacobs_wd_party_wall_20']:.1f}/20 | "
            f"偏转连通 {bd['5_cullen_deflection_connectivity_20']:.1f}/20"
        ),
        "",
        "【1】Ashihara D/H 街道围合度与沿街贴线率",
        (
            f"  - 全城中位 D/H：{m1['city_median_d_over_h']}（黄金区间 0.5–2.0，失格红线 >3.5）"
            f" | 加权贴线率：{m1['weighted_frontage_coverage_pct']:.1f}%（失格红线 <35%）"
        ),
        f"  - 失格街道：{m1['disqualified_street_ids'] or '无'}",
    ]
    for st in m1["streets"]:
        tag = "豁免短阶/桥" if st["exempt_connector"] else st["status"]
        lines.append(
            f"    · {st['id']} ({st['kind']}, {st['length_m']}m): "
            f"中位D/H={st['median_d_over_h']}, 贴线率={st['frontage_coverage_pct']}%, 双侧围合={st['two_sided_enclosure_pct']}% [{tag}]"
        )

    lines.extend(
        [
            "",
            "【2】Caniggia 台地/街坊归属带效率（防缓坡大草坪化）",
            f"  - 大草坪化报警台地（非果园/广场空地率 >72%）：{m2['lawn_alarm_terrace_ids'] or '无'}",
        ]
    )
    for tr in m2["terraces"]:
        ex = "（果园/广场豁免）" if tr["exempt_orchard_or_plaza"] else ""
        lines.append(
            f"    · {tr['id']} (+{tr['elevation_m']}m, {tr['net_area_m2']:.0f}m²): "
            f"建筑+街道={tr['built_plus_street_pct']:.1f}%, 裸露空地率={tr['bare_open_pct']:.1f}% [{tr['status']}]{ex}"
        )

    lines.extend(
        [
            "",
            "【3】Ashihara 18°–27° 主地标仰角与统领度",
            (
                f"  - 主地标 {m3.get('primary_landmark_id')}: 顶点 +{m3.get('apex_y_m')}m, "
                f"净高 {m3.get('monument_height_m')}m, 部件数 {m3.get('part_count')}, "
                f"对民居统领比 {m3.get('height_dominance_ratio')}x"
            ),
            (
                f"  - 原画相机仰角：{m3.get('painter_camera_elevation_deg')}° "
                f"(D/H={m3.get('painter_camera_d_over_h')}, 18°群体统领参考带 14°–28°)"
            ),
        ]
    )
    for wp in m3.get("walk_elevation_profile", []):
        lines.append(
            f"    · {wp['node']} ({wp['street']}, 距 {wp['horiz_dist_m']}m): "
            f"仰角={wp['elevation_deg']}°, D/H={wp['effective_d_over_h']}"
        )

    lines.extend(
        [
            "",
            "【4】Ashihara/Jacobs W/D 立面开间比与山墙连续性",
            (
                f"  - 总建筑 {m4['total_buildings']} 栋（顺街联排占比 {m4['row_building_share_pct']}%）| "
                f"平均面宽 W={m4['mean_bay_w_m']}m | 中位山墙间距 gap={m4['median_party_wall_gap_m']}m | "
                f"共用山墙率(≤0.35m)={m4['party_wall_continuity_pct']}%"
            ),
        ]
    )
    for rr in m4["row_rules"]:
        lines.append(
            f"    · {rr['rule_id']} (沿 {rr['along_street']}, {rr['building_count']}栋): "
            f"W={rr['mean_bay_w_m']}m, W/D={rr['w_over_d']}, gap={rr['median_gap_m']}m, "
            f"门洞密度≈{rr['est_doorways_per_100m_side']}/100m"
        )

    lines.extend(
        [
            "",
            "【5】Cullen 步移景异偏转与路网连通度",
            (
                f"  - 连通分量={m5['connected_components']} | 非门户断头路={m5['unexcused_dead_end_count']} 处 | "
                f"最长单街死直段={m5['max_single_street_straight_m']}m | "
                f"漫游共线死直段={m5['max_walk_collinear_straight_m']}m（红线 ≤60m）"
            ),
            (
                f"  - 漫游全长 {m5['walk_length_m']}m：序列折转事件(≥12°)={m5['walk_serial_turn_events']} 次, "
                f"每 25m 累计偏转={m5['walk_deflection_deg_per_25m']}°"
            ),
            "",
            "【6】Top 3 定量改进处方（[对象 ID] -> [当前实测比值] -> [书本目标区间与修改建议]）",
        ]
    )
    if res["top_3_prescriptions"]:
        for idx, line in enumerate(res["top_3_prescriptions"], 1):
            lines.append(f"  {idx}. {line}")
    else:
        lines.append("  （无高优缺陷，各项指标均符合原著定量区间！）")

    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(
        description="Read-only quantitative architectural & townscape audit for coldstart/<city>."
    )
    parser.add_argument("city_dir", type=Path, help="Path to coldstart/<city> directory")
    parser.add_argument(
        "--write",
        action="store_true",
        help="Explicitly write <city>/build/architect_metrics.json (default: read-only stdout only)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Optional explicit output path for JSON metrics",
    )
    parser.add_argument(
        "--json-only",
        action="store_true",
        help="Print only the JSON object to stdout",
    )
    args = parser.parse_args(argv)

    result = run_audit(args.city_dir)
    json_text = json.dumps(result, ensure_ascii=False, indent=2)

    if args.json_only:
        print(json_text)
    else:
        print(format_chinese_report(result))
        print("\n--- JSON SUMMARY ---")
        print(json_text)

    if args.write:
        target = args.city_dir / "build" / "architect_metrics.json"
        target.write_text(json_text + "\n", encoding="utf-8")
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json_text + "\n", encoding="utf-8")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
