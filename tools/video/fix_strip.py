"""Before / after QA strip from Blender renders (painting-agnostic, $0).

  python tools/video/fix_strip.py <renders dir> <out.png> city:cam_view:cam_close [city:...]

<renders dir>/<city>_<before|after>_<clay|skin>_<cam>/f_0000.png (tools/render_blender.py jobs). For each city: one row
with the painting-camera view and one row with a 2x close-up crop of the street camera (centre 50 %), each as
clay-before | clay-after | skin-before | skin-after.
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

BG = (246, 243, 236)


def main():
    src, out = Path(sys.argv[1]), Path(sys.argv[2])
    rows = []
    for spec in sys.argv[3:]:
        city, cv, cc = spec.split(":")
        rows.append((city, cv, False))
        rows.append((city, cc, True))
    f = ImageFont.truetype("C:/Windows/Fonts/segoeuib.ttf", 26)
    fs = ImageFont.truetype("C:/Windows/Fonts/segoeui.ttf", 22)
    TW, TH = 600, 400
    cols = [("before", "clay"), ("after", "clay"), ("before", "skin"), ("after", "skin")]
    W = 220 + len(cols) * (TW + 12)
    H = 60 + len(rows) * (TH + 14)
    sheet = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(sheet)
    for k, (v, m) in enumerate(cols):
        d.text((220 + k * (TW + 12), 16), f"{m.upper()}  {v}", font=f, fill=(150, 60, 40) if v == "after" else (60, 56, 50))
    for r, (city, cam, close) in enumerate(rows):
        y = 60 + r * (TH + 14)
        d.text((12, y + 8), city, font=f, fill=(40, 36, 32))
        d.text((12, y + 44), cam + (" (2x crop)" if close else ""), font=fs, fill=(100, 92, 84))
        for k, (v, m) in enumerate(cols):
            p = src / f"{city}_{v}_{m}_{cam}" / "f_0000.png"
            if not p.exists():
                continue
            im = Image.open(p).convert("RGB")
            if close:
                w, h = im.size
                im = im.crop((w // 4, h // 4, 3 * w // 4, 3 * h // 4))
            im.thumbnail((TW, TH), Image.LANCZOS)
            sheet.paste(im, (220 + k * (TW + 12) + (TW - im.width) // 2, y + (TH - im.height) // 2))
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)
    print("wrote", out)


if __name__ == "__main__":
    main()
