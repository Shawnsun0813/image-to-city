"""Architectural rules ablation: Rules ON vs Rules OFF on the same spec ($0 API, deterministic, scratch copies only).

  python verification/tools/ablation_rules.py --scratch <dir> [--cities gardanne,hodogaya] [--no_walk]

For each city: copy coldstart/<city> (spec, textures, painting; no architect/ or export/) into <scratch>/<city>_on and
<scratch>/<city>_off, compile with and without `compile_city.py --rules_off`, run the Godot capsule walk test on each
condition's own planned route, then measure the result with geometry written here (independent of the rule code):

  walk           capsule walk test: PASS/FAIL, reached / total waypoints
  D/H            every two-sided street / lane section (every 2 m): facade-to-facade D over mean eave H, share in 0.8-2.0;
                 a house standing in the carriageway gives D ~ 0, i.e. out of band
  floating       street ends hanging > 0.35 m above ground with no connecting street; in-street step jumps > 0.35 m
                 between 0.5 m samples (not climbable by the capsule); junction height mismatches > 0.3 m
  overlaps       house-house / house-landmark footprint overlaps > 10 % of the smaller footprint
  intrusions     houses with footprint points inside a street corridor (half width - 0.05 m)
  hovering       houses with a footprint corner > 0.3 m below the wall foot (no plinth down to the slope)
The main city folders and their specs are never written. Writes <scratch>/ablation.json and prints a table.
"""
from __future__ import annotations

import argparse
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "coldstart/tools"))
import compile_city as cc  # noqa: E402

GODOT = ROOT / ".local/godot/Godot_v4.5.1-stable_win64_console.exe"
DH_LO, DH_HI = cc.DH_RANGE


def copy_city(city: str, dst: Path):
    if dst.exists():
        raise SystemExit(f"{dst} exists: pick a fresh --scratch (this script never deletes)")
    shutil.copytree(ROOT / "coldstart" / city, dst, ignore=shutil.ignore_patterns("architect", "export", "build"))


def compile_city(folder: Path, off: bool) -> dict:
    cmd = [sys.executable, str(ROOT / "coldstart/tools/compile_city.py"), str(folder)] + (["--rules_off"] if off else [])
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    chk = json.loads((folder / "build/checks.json").read_text(encoding="utf-8")) if (folder / "build/checks.json").exists() else {}
    return {"exit": r.returncode, "errors": len(chk.get("errors", [])), "warnings": len(chk.get("warnings", [])),
            "autofix": len(chk.get("autofix", [])), "error_msgs": chk.get("errors", [])[:5]}


def walk(folder: Path) -> dict:
    out = folder / "build/walk_ablation.json"
    r = subprocess.run([str(GODOT), "--headless", "--path", str(ROOT), "res://coldstart/tools/city.tscn", "--",
                        f"--city={folder.as_posix()}", f"--walktest={out.as_posix()}"],
                       capture_output=True, text=True, errors="replace", timeout=900)
    if not out.exists():
        return {"ok": False, "reached": 0, "total": 0, "note": "no walk report (route missing or load failure)",
                "tail": r.stdout[-400:]}
    rep = json.loads(out.read_text(encoding="utf-8"))
    return {"ok": bool(rep["ok"]), "reached": int(rep["reached"]), "total": int(rep["total"]) - 1,
            "walked_m": round(float(rep["walked_m"]), 1), "problems": len(rep["problems"])}


# ---------------------------------------------------------------- geometry
def corners(b):
    return [np.asarray(p, float) for p in cc.City.box_corners(b["c"], b["yaw"], b["w"], b["d"])]


def poly_area(P):
    x, z = np.array(P)[:, 0], np.array(P)[:, 1]
    return 0.5 * abs(float(np.dot(x, np.roll(z, -1)) - np.dot(z, np.roll(x, -1))))


def clip(subject, clipper):
    """Sutherland-Hodgman, convex clipper (counter-clockwise or clockwise handled by orientation sign)"""
    def inside(p, a, b, sgn):
        return sgn * ((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])) >= 0

    def inter(p, q, a, b):
        d1, d2 = q - p, b - a
        den = d1[0] * d2[1] - d1[1] * d2[0]
        if abs(den) < 1e-12:
            return q
        t = ((a[0] - p[0]) * d2[1] - (a[1] - p[1]) * d2[0]) / den
        return p + t * d1
    c = np.array(clipper)
    sgn = 1.0 if (np.dot(c[:, 0], np.roll(c[:, 1], -1)) - np.dot(c[:, 1], np.roll(c[:, 0], -1))) > 0 else -1.0
    out = [np.asarray(p, float) for p in subject]
    for i in range(len(clipper)):
        a, b = np.asarray(clipper[i], float), np.asarray(clipper[(i + 1) % len(clipper)], float)
        inp, out = out, []
        if not inp:
            break
        s = inp[-1]
        for e in inp:
            if inside(e, a, b, sgn):
                if not inside(s, a, b, sgn):
                    out.append(inter(s, e, a, b))
                out.append(e)
            elif inside(s, a, b, sgn):
                out.append(inter(s, e, a, b))
            s = e
    return out


def metrics(folder: Path, off: bool) -> dict:
    L = json.loads((folder / "build/layout.json").read_text(encoding="utf-8"))
    streets = [dict(s, pts=np.array(s["pts"], float), y=np.array(s["y"], float), ground=np.array(s["ground"], float))
               for s in L["streets"]]
    blds = L["buildings"]
    parts = [p for lm in L["landmarks"] for p in (lm.get("parts") or [lm])]
    # --- floating entrances / step jumps / junction mismatches
    tol = cc.JOIN_TOL_UV * max(L["extent_m"])
    floating, jumps, junction = 0, 0, 0
    for k, s in enumerate(streets):
        if s["kind"] == "bridge":
            continue
        others = np.concatenate([o["pts"] for j, o in enumerate(streets) if j != k]) if len(streets) > 1 else np.zeros((0, 2))
        for i in (0, len(s["pts"]) - 1):
            linked = len(others) and np.linalg.norm(others - s["pts"][i], axis=1).min() < tol
            if not linked and s["y"][i] - s["ground"][i] > 0.35:
                floating += 1
        jumps += int((np.abs(np.diff(s["y"])) > 0.35).sum())
        for j, o in enumerate(streets):
            if j <= k or o["kind"] == "bridge":
                continue
            for i in (0, len(s["pts"]) - 1):
                d = np.linalg.norm(o["pts"] - s["pts"][i], axis=1)
                if d.min() < tol and abs(o["y"][int(d.argmin())] - s["y"][i]) > 0.3:
                    junction += 1
    # --- overlaps (> 10 % of the smaller footprint)
    polys = [corners(b) for b in blds]
    areas = [poly_area(p) for p in polys]
    overlaps = 0
    for a in range(len(blds)):
        ca = np.array(blds[a]["c"])
        for b in range(a + 1, len(blds)):
            if np.linalg.norm(ca - np.array(blds[b]["c"])) > (blds[a]["w"] + blds[a]["d"] + blds[b]["w"] + blds[b]["d"]):
                continue
            ip = clip(polys[a], polys[b])
            if len(ip) >= 3 and poly_area(ip) > 0.10 * min(areas[a], areas[b]):
                overlaps += 1
    lm_hits = 0
    for a, pa in enumerate(polys):
        for pr in parts:
            pp = corners(pr)
            ip = clip(pa, pp)
            if len(ip) >= 3 and poly_area(ip) > 0.10 * min(areas[a], poly_area(pp)):
                lm_hits += 1
    # --- street intrusions
    intr = 0
    for b in blds:
        c, s_ = math.cos(b["yaw"]), math.sin(b["yaw"])
        probe = [np.array(b["c"]) + np.array([c * u * b["w"] - s_ * v * b["d"], s_ * u * b["w"] + c * v * b["d"]])
                 for u in (-0.45, -0.2, 0, 0.2, 0.45) for v in (-0.45, -0.2, 0, 0.2, 0.45)]
        if any(np.linalg.norm(st["pts"] - p, axis=1).min() < st["width"] * 0.5 - 0.05 for st in streets for p in probe):
            intr += 1
    # --- hovering corners (no plinth down to the slope): ground from the compiler's own terrain model
    cc.RULES_OFF = off
    city = cc.City(folder)
    city.resolve_terraces()
    city.resolve_streets()
    hover = 0
    for b in blds:
        lo = min(city.walk_height(*p) for p in corners(b))
        if float(b["foot"]) - lo > 0.3:
            hover += 1
    cc.RULES_OFF = False
    # --- D/H on every two-sided street / lane section
    dh_in, dh_out = 0, 0
    for st in streets:
        if st["kind"] not in ("street", "lane"):
            continue
        P = st["pts"]
        for i in range(0, len(P), 4):
            p = P[i]
            tan = P[min(i + 1, len(P) - 1)] - P[max(i - 1, 0)]
            tan = tan / (np.linalg.norm(tan) + 1e-9)
            nrm = np.array([-tan[1], tan[0]])
            side = {1: [], -1: []}
            for b in blds:
                rel = np.array(b["c"]) - p
                aw = np.array([math.cos(b["yaw"]), math.sin(b["yaw"])])
                ad = np.array([-math.sin(b["yaw"]), math.cos(b["yaw"])])
                ext = lambda v: abs(float(aw @ v)) * b["w"] * 0.5 + abs(float(ad @ v)) * b["d"] * 0.5
                if abs(float(rel @ tan)) > ext(tan) + 0.5:
                    continue
                across = float(rel @ nrm)
                face = abs(across) - ext(nrm)
                if -ext(nrm) < face < st["width"] * 0.5 + 6.0:
                    side[1 if across > 0 else -1].append((max(face, 0.0), float(b["h"])))
            if side[1] and side[-1]:
                fl, fr = min(side[1]), min(side[-1])
                dh = (fl[0] + fr[0]) / (0.5 * (fl[1] + fr[1]))
                if DH_LO <= dh <= DH_HI:
                    dh_in += 1
                else:
                    dh_out += 1
    n = dh_in + dh_out
    return {"houses": len(blds), "dh_in": dh_in, "dh_out": dh_out, "dh_in_pct": round(100.0 * dh_in / n, 1) if n else None,
            "floating_entrances": floating, "step_jumps": jumps, "junction_mismatch": junction,
            "overlaps_house": overlaps, "overlaps_landmark": lm_hits, "street_intrusions": intr, "hovering_houses": hover}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scratch", required=True)
    ap.add_argument("--cities", default="gardanne,hodogaya")
    ap.add_argument("--no_walk", action="store_true")
    a = ap.parse_args()
    S = Path(a.scratch)
    S.mkdir(parents=True, exist_ok=True)
    res = {}
    for city in a.cities.split(","):
        for cond, off in (("on", False), ("off", True)):
            f = S / f"{city}_{cond}"
            copy_city(city, f)
            r = {"compile": compile_city(f, off)}
            if (f / "build/layout.json").exists():
                r["metrics"] = metrics(f, off)
                if not a.no_walk:
                    r["walk"] = walk(f)
            res[f"{city}/{cond}"] = r
            print(city, cond, json.dumps(r, ensure_ascii=False))
    (S / "ablation.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
