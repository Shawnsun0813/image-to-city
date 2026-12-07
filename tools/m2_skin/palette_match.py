"""Pull every restyle frame's colour statistics toward the original painting before baking (painting-agnostic, $0).

  python tools/m2_skin/palette_match.py coldstart/<city> export/<city> [--strength 0.5]

Per channel in CIE Lab: x' = x + s * ((x - mu_r) * sd_p / sd_r + mu_p - x), i.e. a partial Reinhard transfer from the
frame's own mean / std (mu_r, sd_r) to the painting's (mu_p, sd_p; inner 80 % of the painting, so mounts and captions
do not count). Fixes palette drift (over-saturated water, invented sunset skies, dark asphalt) without touching
line work. Originals are kept in skin/restyle_raw/ (re-running starts from them).
"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

import numpy as np
from PIL import Image


def srgb_to_lab(rgb):
    c = rgb / 255.0
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    M = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = c @ M.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


def lab_to_srgb(lab):
    fy = (lab[..., 0] + 16) / 116
    fx, fz = fy + lab[..., 1] / 500, fy - lab[..., 2] / 200
    f = np.stack([fx, fy, fz], -1)
    xyz = np.where(f > 0.2069, f ** 3, (f - 16 / 116) / 7.787) * np.array([0.95047, 1.0, 1.08883])
    Mi = np.array([[3.2406, -1.5372, -0.4986], [-0.9689, 1.8758, 0.0415], [0.0557, -0.2040, 1.0570]])
    c = np.clip(xyz @ Mi.T, 0, 1)
    c = np.where(c <= 0.0031308, 12.92 * c, 1.055 * c ** (1 / 2.4) - 0.055)
    return np.clip(c * 255 + 0.5, 0, 255).astype(np.uint8)


def stats(lab):
    v = lab.reshape(-1, 3)
    return v.mean(0), v.std(0) + 1e-6


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("city")
    ap.add_argument("bundle")
    ap.add_argument("--strength", type=float, default=0.5)
    a = ap.parse_args()
    city, skin = Path(a.city), Path(a.bundle) / "skin"
    spec = json.loads((city / "spec.json").read_text(encoding="utf-8"))
    pim = Image.open(city / spec.get("painting", {}).get("file", "painting.jpg")).convert("RGB")
    w, h = pim.size
    pim = pim.crop((int(w * 0.1), int(h * 0.1), int(w * 0.9), int(h * 0.9)))
    pim.thumbnail((800, 800))
    mu_p, sd_p = stats(srgb_to_lab(np.asarray(pim, np.float64)))
    raw = skin / "restyle_raw"
    raw.mkdir(exist_ok=True)
    for f in sorted(skin.glob("restyle_*.png")):
        src = raw / f.name
        if not src.exists():
            shutil.copy2(f, src)
        lab = srgb_to_lab(np.asarray(Image.open(src).convert("RGB"), np.float64))
        mu_r, sd_r = stats(lab)
        target = (lab - mu_r) * (sd_p / sd_r) + mu_p
        out = lab + a.strength * (target - lab)
        Image.fromarray(lab_to_srgb(out)).save(f)
        print(f"{f.name}: L {mu_r[0]:.0f}->{(mu_r + a.strength * (mu_p - mu_r))[0]:.0f}  "
              f"chroma sd a/b {sd_r[1]:.1f}/{sd_r[2]:.1f} -> painting {sd_p[1]:.1f}/{sd_p[2]:.1f}")


if __name__ == "__main__":
    main()
