"""Five deterministic $0 guardrails for terrain, foliage and the M2 skin (painting-agnostic; pure functions + tests).

Used by coldstart/tools/compile_city.py (G1 ridge ends + retaining walls, G2 tree grounding / street clearance,
G5 painting-view foliage occlusion) and verification/tools/glb_check.py (G1 smooth normals, G2 leaf-card foliage,
G3 M2 bake-exclusion whitelist, G4 matte material lock). Unit tests: verification/tools/test_guardrails.py.

  G1 terrain_smooth   ridge ends taper (end height <= 15 % of peak); no retaining wall > WALL_LIMIT_M unless its
                      edge is cliff_outcrop; ridge / terrain meshes carry averaged (non-creased) vertex normals
  G2 tree_grounding   every trunk root on the walking surface (|dy| <= 0.10 m, auto-snap) and outside every street
                      corridor (auto-nudge, else drop); foliage = alpha-clipped card clusters, no solid crown blobs
  G3 bake_exclusion   sky, water, distant ridges and foliage cards never carry a baked (skin_*) texture
  G4 matte_lock       every lit material metallic 0 / roughness 1 (+ specular 0); exact auto-fix available
  G5 view_occlusion   painting view: foreground crowns cover <= 40 % of mid-ground buildings and never the top of
                      the primary landmark
"""
from __future__ import annotations

import math

import numpy as np

WALL_LIMIT_M = 6.0
END_RATIO_MAX = 0.15
HOVER_TOL_M = 0.10
TRUNK_CLEAR_M = 0.35          # trunk radius + margin outside a street half-width
OCCLUSION_MAX = 0.40
CREASE_DEG = 20.0
HARD_EDGE_DEG = 85.0          # dihedral angles above this are intentional edges (right-angle steps, curbs, walls)
CREASE_SHARE_MAX = 0.05
NO_WALL_EDGES = ("slope", "vegetated_slope", "stepped", "stepped_terrace", "cliff_outcrop", "natural")

# ---------------------------------------------------------------- G1


def smoothstep(e0, e1, x):
    t = min(max((x - e0) / (e1 - e0), 0.0), 1.0) if e1 != e0 else 0.0
    return t * t * (3 - 2 * t)


def ridge_crest(rg: dict, u: float) -> float:
    """crest height of a ridge at fraction u along its spine (same envelope as city.gd _build_ridges)"""
    peak = float(rg.get("peak_y", 35.0))
    end_r = float(rg.get("end_ratio", 0.38))
    peak_at = min(max(float(rg.get("peak_at", 0.5)), 0.1), 0.9)
    u_sk = 0.5 * u / peak_at if u < peak_at else 0.5 + 0.5 * (u - peak_at) / (1.0 - peak_at)
    env = math.sin(math.pi * u_sk)
    tw = min(max(float(rg.get("end_taper", 0.32)), 0.05), 0.45)
    taper = smoothstep(0.0, tw, u) * (1.0 - smoothstep(1.0 - tw, 1.0, u))
    return (peak * (end_r + (1.0 - end_r) * env) + 1.2 * math.sin(u * 8.0) * env) * taper


def ridge_end_check(ridges: list) -> list:
    """end height / peak height at both ends; > END_RATIO_MAX = vertical cut-off"""
    bad = []
    for rg in ridges:
        peak = max(ridge_crest(rg, u) for u in np.linspace(0, 1, 97))
        for u in (0.0, 1.0):
            r = abs(ridge_crest(rg, u)) / max(peak, 1e-6)
            if r > END_RATIO_MAX:
                bad.append({"ridge": rg.get("id"), "end": "start" if u == 0 else "end", "ratio": round(r, 3)})
    return bad


def wall_check(terraces: list, ground_fn, step_m: float = 1.0, out_m: float = 1.5) -> list:
    """retaining walls: walk each terrace outline every step_m, read the ground out_m outside it (ground_fn(x, z) =
    top walking surface); wall height = 90th percentile of (terrace y - outside ground). Unmotivated if > WALL_LIMIT_M
    and the edge is a plain wall (cliff_outcrop / slopes / steps are motivated)."""
    bad = []
    for t in terraces:
        edge = str(t.get("edge", "wall"))
        if edge in NO_WALL_EDGES:
            continue
        P = np.asarray(t["poly"], float)
        ccw = 0.5 * float(np.sum(P[:, 0] * np.roll(P[:, 1], -1) - np.roll(P[:, 0], -1) * P[:, 1])) > 0
        drops = []
        for i in range(len(P)):
            a, b = P[i], P[(i + 1) % len(P)]
            seg = b - a
            L = float(np.linalg.norm(seg))
            if L < 1e-6:
                continue
            nrm = np.array([seg[1], -seg[0]]) / L * (1 if ccw else -1)      # outward normal
            for k in np.arange(0.5, L, step_m):
                q = a + seg * (k / L) + nrm * out_m
                drops.append(float(t["y"]) - float(ground_fn(q[0], q[1])))
        if not drops:
            continue
        wall = float(np.percentile(drops, 90))
        if wall > WALL_LIMIT_M:
            bad.append({"terrace": t.get("id"), "edge": edge, "wall_m": round(wall, 2)})
    return bad


def crease_share(positions: np.ndarray, normals: np.ndarray, deg: float = CREASE_DEG, hard: float = HARD_EDGE_DEG) -> float:
    """share of welded vertex positions where duplicates disagree in normal by more than deg but less than hard:
    the soft creases of faceted / flat-shaded organic surfaces (sharp step or wall edges above `hard` are intended)"""
    key = np.round(positions, 3)
    _, inv = np.unique(key, axis=0, return_inverse=True)
    inv = inv.ravel()
    n = normals / (np.linalg.norm(normals, axis=1, keepdims=True) + 1e-9)
    acc = np.zeros((inv.max() + 1, 3))
    np.add.at(acc, inv, n)
    mean = acc / (np.linalg.norm(acc, axis=1, keepdims=True) + 1e-9)
    cosang = np.einsum("ij,ij->i", n, mean[inv])
    # pairwise: a vertex is softly creased if some duplicate differs by deg..hard degrees
    order = np.argsort(inv, kind="stable")
    off = np.zeros(len(inv), dtype=bool)
    lo_c, hi_c = math.cos(math.radians(hard)), math.cos(math.radians(deg))
    starts = np.flatnonzero(np.r_[True, np.diff(inv[order]) != 0])
    ends = np.r_[starts[1:], len(order)]
    for a, b in zip(starts, ends):
        if b - a < 2:
            continue
        ids = order[a:b]
        d = n[ids] @ n[ids].T
        soft = (d < hi_c) & (d > lo_c)
        off[ids] = soft.any(axis=1)
    counts = np.bincount(inv)
    creased = np.zeros_like(counts, dtype=bool)
    np.logical_or.at(creased, inv, off)
    multi = counts > 1
    return float(creased[multi].mean()) if multi.any() else 0.0

# ---------------------------------------------------------------- G2


def _seg_dist(p, a, b):
    ab = b - a
    t = float(np.clip(np.dot(p - a, ab) / max(np.dot(ab, ab), 1e-9), 0.0, 1.0))
    q = a + t * ab
    return float(np.linalg.norm(p - q)), q


def street_dist(p, street) -> tuple:
    pts = np.asarray(street["pts"], float)
    best = (1e9, None)
    for i in range(len(pts) - 1):
        d, q = _seg_dist(p, pts[i], pts[i + 1])
        if d < best[0]:
            best = (d, q)
    return best


def tree_grounding(trees: list, streets: list, ground_fn) -> tuple:
    """returns (kept_trees, log). Auto-fix: snap y to ground_fn(x, z) when off by > HOVER_TOL_M; push a trunk that
    stands in a street corridor out to half-width + 0.6 m along the corridor normal; drop it if it still intrudes
    or the push moved it onto a different ground level (> 1 m step)."""
    kept, log = [], []
    for t in trees:
        p = np.array(t["c"], float)
        t2 = dict(t)
        moved = False
        for _ in range(3):
            hits = [(s, *street_dist(p, s)) for s in streets if s.get("kind") != "bridge"]
            hits = [(s, d, q) for s, d, q in hits if d < float(s["width"]) * 0.5 + TRUNK_CLEAR_M]
            if not hits:
                break
            s, d, q = min(hits, key=lambda h: h[1])
            v = p - q
            nv = v / np.linalg.norm(v) if np.linalg.norm(v) > 1e-6 else np.array([1.0, 0.0])
            p = q + nv * (float(s["width"]) * 0.5 + 0.6)
            moved = True
        still = any(street_dist(p, s)[0] < float(s["width"]) * 0.5 + TRUNK_CLEAR_M for s in streets if s.get("kind") != "bridge")
        g = float(ground_fn(p[0], p[1]))
        if still or (moved and abs(g - float(t["y"])) > 1.0):
            log.append({"group": t.get("group"), "c": [round(float(v), 2) for v in t["c"]], "action": "dropped (in street corridor)"})
            continue
        if moved:
            t2["c"] = [float(p[0]), float(p[1])]
            log.append({"group": t.get("group"), "c": [round(float(v), 2) for v in t["c"]], "action": "nudged out of street",
                        "to": [round(float(v), 2) for v in p]})
        if abs(g - float(t2["y"])) > HOVER_TOL_M:
            log.append({"group": t.get("group"), "c": [round(float(v), 2) for v in t2["c"]], "action": "snapped to ground",
                        "dy": round(g - float(t2["y"]), 3)})
            t2["y"] = g
        kept.append(t2)
    return kept, log


def foliage_card_check(nodes: dict) -> list:
    """nodes: {name: {"alpha_mask": bool, "green_share": float, "is_leaves": bool}} for the vegetation group.
    Each tree / hedge group needs '<group>_leaves' with an alpha-masked material, and its opaque mesh (trunks)
    must not hold solid green crown blobs (green_share > 0.10)."""
    bad = []
    for nm, n in nodes.items():
        if n["is_leaves"]:
            if not n["alpha_mask"]:
                bad.append(f"{nm}: leaf cards without alphaMode MASK")
            continue
        if nm + "_leaves" not in nodes:
            bad.append(f"{nm}: no leaf-card cluster mesh")
        if n["green_share"] > 0.10:
            bad.append(f"{nm}: {n['green_share'] * 100:.0f}% green triangles in the opaque mesh (solid crown blob)")
    return bad

# ---------------------------------------------------------------- G3 / G4


def is_never_bake(name: str) -> str | None:
    if name == "Sky" or name.startswith("Sky"):
        return "sky"
    if name == "Water" or name.startswith("Water_") or name.startswith("water"):
        return "water"
    if name in ("Ridges", "Hill") or name.startswith("Ridge"):
        return "ridge"
    if name.endswith("_leaves"):
        return "foliage"
    return None


def bake_exclusion_check(js: dict) -> list:
    bad = []
    mats = js.get("materials", [])
    for n in js.get("nodes", []):
        role = is_never_bake(n.get("name", ""))
        if role is None or "mesh" not in n:
            continue
        for pr in js["meshes"][n["mesh"]]["primitives"]:
            mi = pr.get("material")
            if mi is not None and str(mats[mi].get("name", "")).startswith("skin_"):
                bad.append(f"{n['name']} ({role}) carries baked material {mats[mi]['name']}")
    return bad


def matte_check(js: dict, fix: bool = False) -> list:
    """glTF defaults metallic to 1: every non-unlit material must state metallic 0 and roughness 1"""
    bad = []
    for m in js.get("materials", []):
        if "KHR_materials_unlit" in m.get("extensions", {}):
            continue
        pbr = m.get("pbrMetallicRoughness", {})
        met, rough = pbr.get("metallicFactor", 1.0), pbr.get("roughnessFactor", 1.0)
        spec = m.get("extensions", {}).get("KHR_materials_specular", {}).get("specularFactor", 0.0)
        if met != 0.0 or rough != 1.0 or spec != 0.0:
            bad.append(f"{m.get('name')}: metallic {met} roughness {rough} specular {spec}")
            if fix:
                m.setdefault("pbrMetallicRoughness", {}).update(metallicFactor=0.0, roughnessFactor=1.0)
                if "KHR_materials_specular" in m.get("extensions", {}):
                    m["extensions"]["KHR_materials_specular"]["specularFactor"] = 0.0
    return bad

# ---------------------------------------------------------------- G5


def _ray_box(o, d, c, yaw, w, dd, y0, y1):
    """ray vs. yaw-rotated box (centre c=(x, z), size w x dd, y0..y1); returns entry t or None"""
    cs, sn = math.cos(-yaw), math.sin(-yaw)
    ox, oz = o[0] - c[0], o[2] - c[1]
    lo = np.array([cs * ox - sn * oz, o[1], sn * ox + cs * oz])
    ld = np.array([cs * d[0] - sn * d[2], d[1], sn * d[0] + cs * d[2]])
    bmin, bmax = np.array([-w / 2, y0, -dd / 2]), np.array([w / 2, y1, dd / 2])
    with np.errstate(divide="ignore", invalid="ignore"):
        t1, t2 = (bmin - lo) / ld, (bmax - lo) / ld
    tn = np.nanmax(np.minimum(t1, t2))
    tf = np.nanmin(np.maximum(t1, t2))
    return float(tn) if tf >= max(tn, 0.0) else None


def _ray_sphere(o, d, c, r):
    oc = o - c
    b = float(np.dot(oc, d))
    q = float(np.dot(oc, oc)) - r * r
    disc = b * b - q
    if disc < 0:
        return None
    t = -b - math.sqrt(disc)
    return t if t > 0 else None


def crown_sphere(t: dict):
    h = float(t["h"])
    cr = t.get("crown", {}) or {}
    form = cr.get("form", "")
    aspect = float(cr.get("aspect_wh", 0.25 if t.get("type") == "cypress" else 1.0))
    if form == "spire" or t.get("type") == "cypress":
        r = max(0.6, h * aspect * 0.5 * 1.1)
        cy = 0.55
    else:
        r = max(0.8, 0.5 * h * min(max(aspect, 0.4), 1.6) * 0.7)
        cy = 0.62
    return np.array([t["c"][0], float(t["y"]) + h * cy, t["c"][1]]), r


def view_occlusion(eye, rays: np.ndarray, buildings: list, trees: list, landmark_top=None) -> dict:
    """rays: (N, 3) unit directions over the painting frame. Mid-ground = buildings between the 10th and 90th
    distance percentile. Returns blocked share of mid-ground building rays and whether the landmark top is hidden."""
    eye = np.asarray(eye, float)
    dist = [np.linalg.norm(np.array([b["c"][0], b["base"], b["c"][1]]) - eye) for b in buildings]
    if buildings:
        lo, hi = np.percentile(dist, 10), np.percentile(dist, 90)
        mid = [b for b, dd in zip(buildings, dist) if lo <= dd <= hi]
    else:
        mid = []
    spheres = [crown_sphere(t) for t in trees]
    hit_b, blocked = 0, 0
    for d in rays:
        tb = None
        for b in mid:
            tt = _ray_box(eye, d, b["c"], float(b.get("yaw", 0.0)), float(b["w"]), float(b["d"]), float(b["base"]),
                          float(b["base"]) + float(b["h"]))
            if tt is not None and (tb is None or tt < tb):
                tb = tt
        if tb is None:
            continue
        hit_b += 1
        for c, r in spheres:
            ts = _ray_sphere(eye, d, c, r)
            if ts is not None and ts < tb:
                blocked += 1
                break
    out = {"midground_rays": hit_b, "blocked_share": round(blocked / hit_b, 3) if hit_b else 0.0, "landmark_hidden": False}
    if landmark_top is not None:
        v = np.asarray(landmark_top, float) - eye
        L = float(np.linalg.norm(v))
        d = v / L
        for c, r in spheres:
            ts = _ray_sphere(eye, d, c, r)
            if ts is not None and ts < L - 1.0:
                out["landmark_hidden"] = True
                break
    return out


def frame_rays(fwd, right, up, f, Wp, Hp, cy_offset=0.0, nx=48, ny=60):
    """unit ray directions on an nx x ny grid over the painting frame (same pinhole as compile_city.project)"""
    us = (np.arange(nx) + 0.5) / nx * Wp
    vs = (np.arange(ny) + 0.5) / ny * Hp
    out = []
    for v in vs:
        for u in us:
            d = np.asarray(fwd) + np.asarray(right) * ((u - Wp / 2.0) / f) + np.asarray(up) * ((Hp * (0.5 + cy_offset) - v) / f)
            out.append(d / np.linalg.norm(d))
    return np.array(out)
