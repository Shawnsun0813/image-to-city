"""Camera paths for the showcase video ($0 API: reads existing export/<city>/cameras.json only).

Writes one --video_frames job json per (clip, format) into <work>/jobs/, then (with --render) runs Godot on each:
    Godot --path . res://coldstart/tools/city.tscn -- --video_frames=<job.json>

Clips (30 fps, smooth ease-in-out; every path stays in the high-coverage front sector):
  A   Gardanne skinned: hold the painting camera 0.5 s, then lift + rotate into the 45-degree diorama (-35 deg)
  B1  Gardanne skinned: 45-degree orbit -35 -> +35 deg          B2  same path, matte clay whitebox.glb
  C0 / C1  Gardanne clay, S7 before / after the G3 street_width patch, close 45-degree view with a slow 12-degree drift
  W   Gardanne clay street-level walk: S8 stone stair toward the belfry, eye 1.6 m on the route centreline, 3 s
  D1  Hodogaya skinned 45-degree orbit (-30 -> +30 deg, 5 s; the edit uses the middle 3 s, frames 30-119); Canaletto / Moret deliberately excluded (user 12-01)
  P_clay  one clay frame at the painting camera (cover triptych)

Formats: h = 1920x1080 (16:9 master), v = 1080x1350 (4:5 middle band of the 9:16 edit, same paths).

  python tools/video/make_paths.py --work export/videos/_work --s7 <dir with glb_before/ and glb_after/> [--render]
"""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
GODOT = ROOT / ".local/godot/Godot_v4.5.1-stable_win64_console.exe"
FPS = 30
FORMATS = {"h": (1920, 1080), "v": (1080, 1350)}
# video-only matte clay: softer key / fill than the bundle diagnostics (shadows stay readable, lit faces below white)
CLAY_LOOK = {"clay_color": "#8f897f", "ambient_energy": 0.5, "sun_energy": 0.7, "background": "#e9e4da"}
S7_TINT = "#c0603a"


def ease(t: float) -> float:
    t = min(max(t, 0.0), 1.0)
    return t * t * t * (t * (6 * t - 15) + 10)   # smootherstep: zero velocity + acceleration at both ends


def ry(a: float) -> np.ndarray:
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def mat_to_quat(m: np.ndarray) -> np.ndarray:
    t = np.trace(m)
    if t > 0:
        s = math.sqrt(t + 1.0) * 2
        q = [0.25 * s, (m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s]
    else:
        i = int(np.argmax(np.diag(m)))
        j, k = (i + 1) % 3, (i + 2) % 3
        s = math.sqrt(1.0 + m[i, i] - m[j, j] - m[k, k]) * 2
        q = [0.0] * 4
        q[0] = (m[k, j] - m[j, k]) / s
        q[1 + i] = 0.25 * s
        q[1 + j] = (m[j, i] + m[i, j]) / s
        q[1 + k] = (m[k, i] + m[i, k]) / s
    q = np.array(q)
    return q / np.linalg.norm(q)


def quat_to_mat(q: np.ndarray) -> np.ndarray:
    w, x, y, z = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def slerp(a: np.ndarray, b: np.ndarray, t: float) -> np.ndarray:
    d = float(np.dot(a, b))
    if d < 0:
        b, d = -b, -d
    if d > 0.9995:
        q = a + t * (b - a)
        return q / np.linalg.norm(q)
    th = math.acos(d)
    return (math.sin((1 - t) * th) * a + math.sin(t * th) * b) / math.sin(th)


class Pose:
    """eye, rotation (columns right / up / back), normalised lens: tan_y = tan(fov_y/2), (ox, oy) principal offset / fy."""

    def __init__(self, eye, rot, tan_y, ox=0.0, oy=0.0, vw=1.0):
        self.eye, self.rot, self.tan_y, self.ox, self.oy = np.asarray(eye, float), np.asarray(rot, float), tan_y, ox, oy
        self.vw = vw   # vertical band lens: 0 = exact (painting camera, 4:5 = the painting's own aspect), 1 = widened

    @staticmethod
    def from_record(c: dict) -> "Pose":
        m = np.array(c["world_from_camera"], float)
        k, h, w = c["intrinsics"], float(c["height"]), float(c["width"])
        return Pose(m[:3, 3], m[:3, :3], h * 0.5 / k["fy"], (k["cx"] - w * 0.5) / k["fx"], (k["cy"] - h * 0.5) / k["fy"],
                    0.0 if c.get("role") == "painting" else 1.0)

    def orbit(self, pivot: np.ndarray, ang: float) -> "Pose":
        r = ry(ang)
        return Pose(pivot + r @ (self.eye - pivot), r @ self.rot, self.tan_y, self.ox, self.oy, self.vw)

    def record(self, name: str, w: int, h: int, fit: str) -> dict:
        tan_y = self.tan_y
        if fit == "v":   # vertical band: keep 74% of the 16:9 horizontal field so the town spans the frame width
            tan_x16 = self.tan_y * 16 / 9
            tan_y = self.tan_y + (max(self.tan_y, 0.74 * tan_x16 * h / w) - self.tan_y) * self.vw
        fy = h * 0.5 / tan_y
        m = np.eye(4)
        m[:3, :3], m[:3, 3] = self.rot, self.eye
        return {"name": name, "width": w, "height": h, "world_from_camera": m.tolist(),
                "intrinsics": {"fx": fy, "fy": fy, "cx": w * 0.5 + self.ox * fy, "cy": h * 0.5 + self.oy * fy}}


def lerp_pose(a: Pose, b: Pose, t: float) -> Pose:
    rot = quat_to_mat(slerp(mat_to_quat(a.rot), mat_to_quat(b.rot), t))
    lin = lambda x, y: x + (y - x) * t
    return Pose(lin(a.eye, b.eye), rot, lin(a.tan_y, b.tan_y), lin(a.ox, b.ox), lin(a.oy, b.oy), lin(a.vw, b.vw))


def site_pivot(p: Pose) -> np.ndarray:
    """the overview camera looks at the site centre (x = z = 0): the point of the view ray nearest the vertical axis"""
    f = -p.rot[:, 2]
    fh = np.array([f[0], 0, f[2]])
    t = -float(np.dot(np.array([p.eye[0], 0, p.eye[2]]), fh)) / float(np.dot(fh, fh))
    return p.eye + f * t


def look_pose(target, yaw: float, pitch_deg: float, dist: float, fov_y_deg: float) -> Pose:
    fwd_h = np.array([math.sin(yaw), 0, -math.cos(yaw)])
    pr = math.radians(pitch_deg)
    eye = np.asarray(target, float) - fwd_h * dist * math.cos(pr) + np.array([0, 1, 0]) * dist * math.sin(pr)
    f = (np.asarray(target, float) - eye)
    f /= np.linalg.norm(f)
    right = np.cross(f, [0, 1, 0])
    right /= np.linalg.norm(right)
    up = np.cross(right, f)
    return Pose(eye, np.stack([right, up, -f], 1), math.tan(math.radians(fov_y_deg) * 0.5))


def cams(city: str) -> dict:
    d = json.loads((ROOT / f"export/{city}/cameras.json").read_text(encoding="utf-8"))
    return {c["name"]: c for c in d["cameras"]}


def layout(city: str) -> dict:
    return json.loads((ROOT / f"coldstart/{city}/build/layout.json").read_text(encoding="utf-8"))


def orbit_frames(base: Pose, n: int, a0: float, a1: float) -> list[Pose]:
    piv = site_pivot(base)
    return [base.orbit(piv, math.radians(a0 + (a1 - a0) * ease(i / (n - 1)))) for i in range(n)]


def walk_frames(L: dict, street: str, n: int, start_m: float, run_m: float, eye_h: float = 1.6,
                fov_y_deg: float = 70.0, look_mix: float = 0.30, pitch_deg: float = 12.0, shift_y: float = 0.34) -> list[Pose]:
    """camera on the planned walk route (compiler waypoints of `street`, smoothed), eye_h above the walking surface,
    looking half along the path and half at the goal landmark's highest part (the belfry); smootherstep speed profile"""
    wps = [w for w in L["walk"]["waypoints"] if w["street"] == street]
    P = np.array([[w["x"], w["y"], w["z"]] for w in wps], float)
    seg = np.linalg.norm(np.diff(P[:, [0, 2]], axis=0), axis=1)
    cum = np.concatenate([[0], np.cumsum(seg)])
    at = lambda d: np.array([np.interp(d, cum, P[:, k]) for k in range(3)])
    goal = next(l for l in L["landmarks"] if l["id"] == L["walk"].get("goal"))
    top = max((goal.get("parts") or [goal]), key=lambda pr: float(pr["base"]) + float(pr["h"]))
    focus = np.array([top["c"][0], float(top["base"]) + float(top["h"]) * 0.5, top["c"][1]])
    out = []
    for i in range(n):
        d = start_m + run_m * ease(i / (n - 1))
        # 1.5 m moving average along the route keeps the eye height smooth over the stair treads
        eye = np.mean([at(d + o) for o in np.linspace(-0.75, 0.75, 7)], axis=0) + np.array([0, eye_h, 0])
        ahead = np.mean([at(d + 6.0 + o) for o in np.linspace(-1, 1, 5)], axis=0) + np.array([0, eye_h, 0])
        # architectural-photo framing: near-level view (pitch_deg) + vertical lens shift instead of tilting up,
        # so the belfry and house walls stay vertical; heading = mix of the stair direction and the belfry bearing
        h1 = (ahead - eye)[[0, 2]]
        h2 = (focus - eye)[[0, 2]]
        hd = (1 - look_mix) * h1 / np.linalg.norm(h1) + look_mix * h2 / np.linalg.norm(h2)
        hd /= np.linalg.norm(hd)
        pr = math.radians(pitch_deg)
        f = np.array([hd[0] * math.cos(pr), math.sin(pr), hd[1] * math.cos(pr)])
        right = np.cross(f, [0, 1, 0])
        right /= np.linalg.norm(right)
        up = np.cross(right, f)
        out.append(Pose(eye, np.stack([right, up, -f], 1), math.tan(math.radians(fov_y_deg) * 0.5), 0.0, shift_y, vw=0.5))   # vertical band: half-way widened so the belfry stays in frame
    return out


def walk_route(L: dict, i0: int, i1: int, n: int, eye_h: float = 1.6, fov_y_deg: float = 62.0, pitch_deg: float = 4.0,
               shift_y: float = 0.10, look_ahead_m: float = 7.0, smooth_m: float = 3.0) -> list[Pose]:
    """'walking through the town': glide along the walk-test route from waypoint i0 to i1 (the same polyline the capsule
    walked), eye eye_h above the path, heading = the route a few metres ahead (smoothed over smooth_m so corners turn
    gently), near-level view with a small lens shift; constant cruise speed with eased start / stop"""
    wps = L["walk"]["waypoints"][i0:i1 + 1]
    P = np.array([[w["x"], w["y"], w["z"]] for w in wps], float)
    seg = np.linalg.norm(np.diff(P[:, [0, 2]], axis=0), axis=1)
    cum = np.concatenate([[0], np.cumsum(seg)])
    total = float(cum[-1])
    at = lambda d: np.array([np.interp(d, cum, P[:, k]) for k in range(3)])

    def speed_profile(t):   # 15 % ease-in, constant cruise, 15 % ease-out (feels like walking, not an orbit)
        a = 0.15
        v = 1.0 / (1.0 - a)
        if t < a:
            return v * t * t / (2 * a)
        if t > 1 - a:
            return 1.0 - v * (1 - t) ** 2 / (2 * a)
        return v * (t - a / 2)
    span = total - look_ahead_m * 0.4
    out = []
    for i in range(n):
        d = span * speed_profile(i / (n - 1))
        # eye: short window only (a wide one cuts corners toward the inner walls); heading keeps the wide window
        eye = np.mean([at(d + o) for o in np.linspace(-0.6, 0.6, 5)], axis=0) + np.array([0, eye_h, 0])
        ahead = np.mean([at(d + look_ahead_m + o) for o in np.linspace(-smooth_m / 2, smooth_m / 2, 9)], axis=0) + np.array([0, eye_h, 0])
        hd = (ahead - eye)[[0, 2]]
        hd /= np.linalg.norm(hd)
        climb = math.degrees(math.atan2(float(ahead[1] - eye[1]), float(np.linalg.norm((ahead - eye)[[0, 2]]))))
        pr = math.radians(pitch_deg + 0.5 * climb)   # look a little up a stair, level on the flat
        f = np.array([hd[0] * math.cos(pr), math.sin(pr), hd[1] * math.cos(pr)])
        right = np.cross(f, [0, 1, 0])
        right /= np.linalg.norm(right)
        up = np.cross(right, f)
        out.append(Pose(eye, np.stack([right, up, -f], 1), math.tan(math.radians(fov_y_deg) * 0.5), 0.0, shift_y, vw=0.5))
    return out


def build_jobs(work: Path, s7: Path | None, probe: bool = False, hpatch: Path | None = None) -> list[Path]:
    jobs = []
    g = cams("gardanne")
    pal = layout("gardanne")["palette"]
    sun = {"sun_az_deg": float(pal.get("sun_azimuth_deg", -140)), "sun_alt_deg": float(pal.get("sun_altitude_deg", 44)),
           **CLAY_LOOK}
    paint, el = Pose.from_record(g["painting"]), Pose.from_record(g["elevated_45"])
    piv = site_pivot(el)
    el_start = el.orbit(piv, math.radians(-35))
    # A: 15 hold frames + 105 lift frames (rotation slerped, eye eased, lens offset eased to centred)
    a = [paint] * 15 + [lerp_pose(paint, el_start, ease(i / 104)) for i in range(105)]
    b = orbit_frames(el, 180, -35, 35)
    clips = {"A": ("export/gardanne/skin/whitebox_skinned.glb", {}, a),
             "B1": ("export/gardanne/skin/whitebox_skinned.glb", {}, b),
             "B2": ("export/gardanne/whitebox.glb", {"clay": True, **sun}, b)}
    if s7 is not None:
        L = layout("gardanne")
        st = next(s for s in L["streets"] if s["id"] == "S7")
        pts = np.array(st["pts"], float)
        tgt = np.array([pts[:, 0].mean(), float(np.mean(st["y"])), pts[:, 1].mean()])
        yaw = float(L["camera"]["yaw"])
        c = [look_pose(tgt, yaw + math.radians(-6 + 12 * ease(i / 119)), 45, 70.0, 40.0) for i in range(120)]
        clips["C0"] = (str(s7 / "glb_before/whitebox.glb"), {"clay": True, **sun, "highlight": {"S7": S7_TINT}}, c)
        clips["C1"] = (str(s7 / "glb_after/whitebox.glb"), {"clay": True, **sun, "highlight": {"S7": S7_TINT}}, c)
    # W: street-level clay walk on the Gardanne route, last stone stair (S8) toward the belfry, eye 1.6 m, 3 s
    Lg = layout("gardanne")
    clips["W"] = ("export/gardanne/whitebox.glb", {"clay": True, **sun}, walk_frames(Lg, "S8", 90, start_m=1.5, run_m=6.0))
    # D: Hodogaya only (user 12-01: Canaletto / Moret skins are not showcase quality yet, keep them out of the cut)
    glb = ROOT / "export/hodogaya/skin/whitebox_skinned.glb"
    if glb.exists():
        clips["D1"] = (str(glb.relative_to(ROOT)), {}, orbit_frames(Pose.from_record(cams("hodogaya")["elevated_45"]), 150, -30, 30))
    else:
        print(f"skip D1: {glb} missing")
    # GW: Gardanne skinned walk through the town (S2 -> S4 stair), 5.5 s, passes the trained walk_0 / walk_1 views
    clips["GW"] = ("export/gardanne/skin/whitebox_skinned.glb", {}, walk_route(Lg, 6, 12, 165))
    # ---- case 2: Hodogaya at the same level (painting lift, skin / clay orbit, skinned walk, Patch S3 lane -> street)
    hc = cams("hodogaya")
    Lh = layout("hodogaya")
    hpal = Lh["palette"]
    hsun = {"sun_az_deg": float(hpal.get("sun_azimuth_deg", -140)), "sun_alt_deg": float(hpal.get("sun_altitude_deg", 44)),
            **CLAY_LOOK}
    hpaint, hel = Pose.from_record(hc["painting"]), Pose.from_record(hc["elevated_45"])
    hel_start = hel.orbit(site_pivot(hel), math.radians(-25))
    clips["HA"] = ("export/hodogaya/skin/whitebox_skinned.glb", {},
                   [hpaint] * 15 + [lerp_pose(hpaint, hel_start, ease(i / 104)) for i in range(105)])
    hb = orbit_frames(hel, 135, -25, 25)
    clips["HB1"] = ("export/hodogaya/skin/whitebox_skinned.glb", {}, hb)
    clips["HB2"] = ("export/hodogaya/whitebox.glb", {"clay": True, **hsun}, hb)
    # HW: off the Shinmachi bridge into the Tokaido (bridge neck -> main street), passes walk_0 / walk_1, 5.5 s
    clips["HW"] = ("export/hodogaya/skin/whitebox_skinned.glb", {}, walk_route(Lh, 9, 16, 165))
    if hpatch is not None:
        st = next(x for x in Lh["streets"] if x["id"] == "S3_west_loop")
        pts = np.array(st["pts"], float)
        tgt = np.array([pts[:, 0].mean(), float(np.mean(st["y"])), pts[:, 1].mean()])
        yaw = float(Lh["camera"]["yaw"])
        hcp = [look_pose(tgt, yaw + math.radians(-6 + 12 * ease(i / 119)), 45, 60.0, 40.0) for i in range(120)]
        for k, v in (("HC0", "before"), ("HC1", "after")):
            clips[k] = (str(hpatch / f"glb_{v}/whitebox.glb"), {"clay": True, **hsun, "highlight": {"S3_west_loop": S7_TINT}}, hcp)
    # cover: painting camera in the video clay look (one frame)
    clips["P_clay"] = ("export/gardanne/whitebox.glb", {"clay": True, **sun}, [paint])
    (work / ("jobs_probe" if probe else "jobs")).mkdir(parents=True, exist_ok=True)
    for key, (glb, extra, poses) in clips.items():
        if probe:   # first / middle / last frame only, separate folder: quick look before the full render
            poses = [poses[0], poses[len(poses) // 2], poses[-1]]
        for fmt, (w, h) in FORMATS.items():
            out = work / ("probe" if probe else "frames") / f"{key}_{fmt}"
            gp = Path(glb) if Path(glb).is_absolute() else ROOT / glb
            job = {"glb": gp.as_posix(), "out": out.resolve().as_posix(), "width": w, "height": h, **extra,
                   "frames": [p.record(f"f{i:04d}", w, h, fmt) for i, p in enumerate(poses)]}
            jp = work / ("jobs_probe" if probe else "jobs") / f"{key}_{fmt}.json"
            jp.write_text(json.dumps(job), encoding="utf-8")
            jobs.append(jp)
    return jobs


def render(jobs: list[Path], only: str | None) -> None:
    for jp in jobs:
        if only and not jp.stem.startswith(tuple(only.split(","))):
            continue
        t0 = time.time()
        r = subprocess.run([str(GODOT), "--path", str(ROOT), "res://coldstart/tools/city.tscn", "--",
                            f"--video_frames={jp.resolve().as_posix()}"], capture_output=True, text=True, errors="replace")
        ok = [ln for ln in r.stdout.splitlines() if "video_frames" in ln or "FAILED" in ln]
        print(f"{jp.stem}: exit {r.returncode} {time.time() - t0:.1f} s  {' | '.join(ok)}")
        if r.returncode != 0:
            print(r.stdout[-2000:], r.stderr[-2000:])
            sys.exit(1)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work", default="export/videos/_work")
    ap.add_argument("--s7", help="dir holding glb_before/whitebox.glb and glb_after/whitebox.glb (S7 patch demo)")
    ap.add_argument("--hpatch", help="dir holding Hodogaya glb_before/ and glb_after/ (S3_west_loop patch demo)")
    ap.add_argument("--render", action="store_true")
    ap.add_argument("--probe", action="store_true", help="3 frames per clip into <work>/probe (layout check)")
    ap.add_argument("--only", help="comma list of job prefixes, e.g. A_h,B1")
    a = ap.parse_args()
    work = Path(a.work) if Path(a.work).is_absolute() else ROOT / a.work
    jobs = build_jobs(work, Path(a.s7) if a.s7 else None, a.probe, Path(a.hpatch) if a.hpatch else None)
    print(f"{len(jobs)} jobs -> {work / 'jobs'}")
    if a.render:
        render(jobs, a.only)


if __name__ == "__main__":
    main()
