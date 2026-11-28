"""Region masks for the painting projection (where each painted pixel is allowed to land).

R = water  (sea / river / bay: only water surfaces may receive these pixels)
G = far    (sky, far mountains, waterfall, hills behind the town: only background hills / matte may receive them)
Usage: python tools/projection_masks.py  → art/projection/01-harbor_mask.png (+ preview in verification/diag/)
The far/near boundary is a hand-traced skyline of the town in painting pixels (provenance: 根据原画推断).
"""
import os, sys
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "harbor-five-views", "01-harbor.png")
OUT = os.path.join(ROOT, "art", "projection", "01-harbor_mask.png")

# Skyline of the walkable town in the 1536×1024 painting: everything above this line is "far".
# Traced along the top of the temple, the hill-street roofs, the station's backdrop hills, the opposite bank and the sea horizon.
SKYLINE = [(0, 75), (120, 70), (330, 88), (400, 165), (470, 205), (560, 228), (640, 245), (720, 255),
           (800, 245), (880, 240), (960, 250), (1040, 255), (1120, 262), (1200, 268), (1290, 262), (1380, 240), (1460, 225), (1536, 220)]


def main():
    im = Image.open(SRC).convert("RGB")
    w, h = im.size
    hsv = np.asarray(im.convert("HSV")).astype(float) / 255.0
    hue, sat, val = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    # water: saturated blues/cyans below the skyline
    water = (hue > 0.48) & (hue < 0.66) & (sat > 0.30) & (val > 0.30)
    far = Image.new("L", (w, h), 0)
    ImageDraw.Draw(far).polygon([(0, 0), (w, 0)] + [(x, y) for x, y in reversed(SKYLINE)][::-1] + [], fill=0)
    poly = [(0, 0), (w, 0), (w, SKYLINE[-1][1])] + [(x, y) for x, y in reversed(SKYLINE)]
    ImageDraw.Draw(far).polygon(poly, fill=255)
    far = np.asarray(far) > 127
    water &= ~far
    # clean up speckle: keep water only in reasonably solid blobs
    water_img = Image.fromarray((water * 255).astype(np.uint8)).filter(ImageFilter.MedianFilter(7)).filter(ImageFilter.MaxFilter(3))
    water = np.asarray(water_img) > 127
    # drop small blobs (blue clothes, blue-grey roofs): keep only connected water regions larger than 2500 px
    from scipy import ndimage
    lab, n = ndimage.label(water)
    sizes = ndimage.sum(water, lab, range(1, n + 1))
    keep = np.zeros(n + 1, bool)
    keep[1:] = sizes > 2500
    water = keep[lab]
    out = np.zeros((h, w, 3), np.uint8)
    out[..., 0] = water * 255
    out[..., 1] = far * 255
    Image.fromarray(out).save(OUT)
    preview = Image.blend(im, Image.fromarray(out), 0.45)
    os.makedirs(os.path.join(ROOT, "verification", "diag"), exist_ok=True)
    preview.save(os.path.join(ROOT, "verification", "diag", "projection_mask_preview.png"))
    sys.stdout.reconfigure(encoding="utf-8")
    print(f"mask → {os.path.relpath(OUT, ROOT)}  water {water.mean():.1%}  far {far.mean():.1%}")


if __name__ == "__main__":
    main()
