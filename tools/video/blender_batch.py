"""Resumable Blender batch for the showcase clips ($0): renders the make_paths.py jobs with tools/render_blender.py.

  python tools/video/blender_batch.py --jobs <work>/jobs --out <frames dir> [--budget 500] [--only A_,B1_]

Each call renders until --budget seconds are used, then stops; frames already on disk are skipped, so the next call
continues where this one ended (fits short foreground sessions and survives a killed process). Prints what is left.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BLENDER = Path("C:/Program Files/Blender Foundation/Blender 5.2/blender.exe")
# clip -> frames used by the edit (assemble.py: N_B = 135 for the orbit wipes)
PLAN = ["A", "B1:135", "B2:135", "GW", "C0", "C1", "P_clay",
        "HA", "HB1:135", "HB2:135", "HW", "HC0", "HC1"]
CHUNK = 60


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--jobs", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--budget", type=float, default=500)
    ap.add_argument("--only", default="")
    ap.add_argument("--samples", default="16")
    a = ap.parse_args()
    t0 = time.time()
    jobs, out = Path(a.jobs), Path(a.out)
    todo = []
    for item in PLAN:
        name, _, n = item.partition(":")
        for fmt in ("h", "v"):
            key = f"{name}_{fmt}"
            if a.only and not key.startswith(tuple(a.only.split(","))):
                continue
            jp = jobs / f"{key}.json"
            if not jp.exists():
                continue
            total = len(json.loads(jp.read_text(encoding="utf-8"))["frames"])
            total = min(total, int(n)) if n else total
            have = {int(p.stem[2:]) for p in (out / key).glob("f_*.png")} if (out / key).exists() else set()
            missing = [i for i in range(total) if i not in have]
            if missing:
                todo.append((key, jp, missing))
    for key, jp, missing in todo:
        while missing and time.time() - t0 < a.budget:
            lo = missing[0]
            hi = min(lo + CHUNK, missing[-1] + 1)
            r = subprocess.run([str(BLENDER), "-b", "--factory-startup", "--python", str(ROOT / "tools/render_blender.py"), "--",
                                "--job", str(jp), "--out", str(out / key), "--range", f"{lo}:{hi}", "--engine", "eevee",
                                "--samples", a.samples], capture_output=True, text=True, errors="replace")
            ok = [l for l in r.stdout.splitlines() if "render_blender OK" in l]
            print(key, f"{lo}:{hi}", ok[0].split("frames=")[1] if ok else ("FAILED " + r.stdout[-300:] + r.stderr[-300:]))
            if not ok:
                return
            missing = [i for i in missing if i >= hi]
    left = sum(len(m) for _, _, m in todo) if False else None
    rem = []
    for item in PLAN:
        name, _, n = item.partition(":")
        for fmt in ("h", "v"):
            key = f"{name}_{fmt}"
            jp = jobs / f"{key}.json"
            if not jp.exists():
                continue
            total = len(json.loads(jp.read_text(encoding="utf-8"))["frames"])
            total = min(total, int(n)) if n else total
            have = len(list((out / key).glob("f_*.png"))) if (out / key).exists() else 0
            if have < total:
                rem.append(f"{key} {have}/{total}")
    print("remaining:", ", ".join(rem) if rem else "none", f"({time.time() - t0:.0f} s this call)")


if __name__ == "__main__":
    main()
