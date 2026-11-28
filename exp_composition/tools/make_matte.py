"""Build the matte (绘景层) plate for the composition experiment.

Binary composition split:
  physical layer = everything compiled into 3D except far ridges (terraces, water, streets, buildings, landmarks, trees)
  matte layer    = everything else in the painting view: the painting's own pixels, projected back from the painting camera
Pixels the physical layer covers are removed from the plate and filled by inpainting (so near objects do not
ghost onto the backdrop when seen from other viewpoints). No per-painting numbers.

Usage: python exp_composition/tools/make_matte.py exp_composition/<city>
Writes <city>/build/matte.png (+ matte_mask.png for inspection).
"""
import sys, json, copy
from pathlib import Path
import numpy as np, cv2

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "verification" / "tools"))
import fidelity_audit as fa  # noqa: E402

city = Path(sys.argv[1])
spec = json.loads((city / "spec.json").read_text(encoding="utf-8"))
L = json.loads((city / "build/layout.json").read_text(encoding="utf-8"))
W, H = spec["painting"]["size_px"]
paint = cv2.resize(cv2.imread(str(city / spec["painting"]["file"])), (W, H))

Lp = copy.deepcopy(L)
Lp["ridges"] = []  # ridges go to the matte layer
cam = fa.Cam(L["camera"], (W, H))
cmap, _, _ = fa.build_raster(Lp, cam, horizon_ground=False)
phys = (cmap != fa.CID["sky"]).astype(np.uint8)
phys = cv2.dilate(phys, np.ones((5, 5), np.uint8))  # small safety margin around physical silhouettes

# inpaint the physical area at reduced scale (fast), then composite back at full res
s = 640.0 / max(W, H)
small = cv2.resize(paint, (int(W * s), int(H * s)), interpolation=cv2.INTER_AREA)
msmall = cv2.resize(phys * 255, (small.shape[1], small.shape[0]), interpolation=cv2.INTER_NEAREST)
filled = cv2.inpaint(small, msmall, 9, cv2.INPAINT_TELEA)
filled = cv2.GaussianBlur(filled, (0, 0), 2.0)
filled = cv2.resize(filled, (W, H), interpolation=cv2.INTER_CUBIC)
m3 = cv2.GaussianBlur(phys.astype(np.float32), (0, 0), 1.5)[..., None]
plate = (paint * (1 - m3) + filled * m3).astype(np.uint8)
(city / "build").mkdir(exist_ok=True)
cv2.imwrite(str(city / "build/matte.png"), plate)
cv2.imwrite(str(city / "build/matte_mask.png"), phys * 255)
print(f"matte {W}x{H}: matte share {100 * (1 - phys.mean()):.1f}% of frame")
