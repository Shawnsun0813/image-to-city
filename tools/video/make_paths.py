"""Camera paths for the showcase video ($0 API: reads existing export/<city>/cameras.json only).

Writes one --video_frames job json per (clip, format) into <work>/jobs/, then (with --render) runs Godot on each:
    Godot --path . res://coldstart/tools/city.tscn -- --video_frames=<job.json>

Clips (30 fps, smooth ease-in-out; every path stays in the high-coverage front sector):
  A   Gardanne skinned: hold the painting camera 0.5 s, then lift + rotate into the 45-degree diorama (-35 deg)
  B1  Gardanne skinned: 45-degree orbit -35 -> +35 deg          B2  same path, matte clay whitebox.glb
  C0 / C1  Gardanne clay, S7 before / after the G3 street_width patch, close 45-degree view with a slow 12-degree drift
  D1  Hodogaya skinned 45-degree orbit (-30 -> +30 deg, 5 s); Canaletto / Moret deliberately excluded (user 12-01)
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


def build_jobs(work: Path, s7: Path | None, probe: bool = False) -> list[Path]:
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
    # D: Hodogaya only (user 12-01: Canaletto / Moret skins are not showcase quality yet, keep them out of the cut)
    glb = ROOT / "export/hodogaya/skin/whitebox_skinned.glb"
    if glb.exists():
        clips["D1"] = (str(glb.relative_to(ROOT)), {}, orbit_frames(Pose.from_record(cams("hodogaya")["elevated_45"]), 150, -30, 30))
    else:
        print(f"skip D1: {glb} missing")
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
    ap.add_argument("--render", action="store_true")
    ap.add_argument("--probe", action="store_true", help="3 frames per clip into <work>/probe (layout check)")
    ap.add_argument("--only", help="comma list of job prefixes, e.g. A_h,B1")
    a = ap.parse_args()
    work = Path(a.work) if Path(a.work).is_absolute() else ROOT / a.work
    jobs = build_jobs(work, Path(a.s7) if a.s7 else None, a.probe)
    print(f"{len(jobs)} jobs -> {work / 'jobs'}")
    if a.render:
        render(jobs, a.only)


if __name__ == "__main__":
    main()
