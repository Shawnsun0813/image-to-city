"""Curated showcase tour for an M2 bundle (painting-agnostic, $0).

  python tools/m2_skin/showcase.py export/<city>            # write skin/showcase_cams.json
  Godot ... -- "--showcase=<abs export/<city>>"              # render skin/showcase/*.png (city.gd)
  python tools/m2_skin/showcase.py export/<city> --sheet    # assemble skin/showcase_sheet.png

Tour = the painting camera, three 45-degree diorama orbits of the overview camera (0 / 120 / 240 deg about the point
where its view axis meets the ground), and the 2-3 best-covered main-street views: training walk cameras ranked by
how faithfully the baked model reproduces their restyle (skin_report render_vs_restyle), skipping views whose restyle
invented a lot of content (edge precision < 0.6) - so the tour avoids unseen back alleys and tree interiors.
"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]


def roty(a):
    c, s = np.cos(a), np.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def build(b):
    cj = json.loads((b / "cameras.json").read_text(encoding="utf-8"))
    cams = {c["name"]: c for c in cj["cameras"]}
    out = []
    hero = next((c for c in cj["cameras"] if c["role"] == "painting"), None)
    if hero:
        out.append({**hero, "name": "01_painting_view"})
    ov = next((c for c in cj["cameras"] if c["role"] == "overview"), None)
    if ov:
        M = np.array(ov["world_from_camera"]); R = M[:3, :3]; t = M[:3, 3]
        fwd = -R[:, 2]
        s_ = -t[1] / fwd[1] if fwd[1] < -1e-3 else 120.0
        centre = t + fwd * s_
        for k, ang in enumerate((0, 120, 240)):
            Ry = roty(np.radians(ang))
            M2 = np.eye(4); M2[:3, :3] = Ry @ R; M2[:3, 3] = centre + Ry @ (t - centre)
            out.append({**ov, "name": f"0{k + 2}_diorama_{ang:03d}", "world_from_camera": M2.tolist()})
    rep = json.loads((b / "skin" / "skin_report.json").read_text(encoding="utf-8")) if (b / "skin" / "skin_report.json").exists() else {}
    log = json.loads((b / "skin" / "restyle_log.json").read_text(encoding="utf-8")) if (b / "skin" / "restyle_log.json").exists() else {}
    rvr = rep.get("render_vs_restyle", {})
    walks = [c for c in cj["cameras"] if c["role"] == "walk"]
    ranked = []
    for c in walks:
        prec = (log.get("views", {}).get(c["name"], {}) or {}).get("edge_precision", 1.0)
        diff = (rvr.get(c["name"], {}) or {}).get("diff", 50.0)
        if prec < 0.6:
            continue
        ranked.append((diff, c))
    ranked.sort(key=lambda x: x[0])
    if not ranked:
        ranked = [(0, c) for c in walks]
    for k, (_, c) in enumerate(ranked[:3]):
        out.append({**c, "name": f"0{k + 5}_street_{c['name']}"})
    (b / "skin" / "showcase_cams.json").write_text(json.dumps({**cj, "cameras": out}, indent=1), encoding="utf-8")
    print("showcase:", [c["name"] for c in out])


def sheet(b):
    city = ROOT / "coldstart" / b.name
    sp = json.loads((city / "spec.json").read_text(encoding="utf-8"))
    tiles = [("original painting", Image.open(city / sp["painting"]["file"]).convert("RGB"))]
    names = [c["name"] for c in json.loads((b / "skin" / "showcase_cams.json").read_text(encoding="utf-8"))["cameras"]]
    for nm in names:                     # only this tour's frames (never stale files from an earlier tour)
        f = b / "skin" / "showcase" / f"{nm}.png"
        if f.exists():
            tiles.append((nm, Image.open(f).convert("RGB")))
    H = 300
    tiles = [(n, im.resize((int(im.width * H / im.height), H))) for n, im in tiles]
    rows, row, w = [], [], 0
    for t in tiles:
        if row and w + t[1].width > 2200:
            rows.append(row); row, w = [], 0
        row.append(t); w += t[1].width + 8
    if row:
        rows.append(row)
    W = max(sum(im.width + 8 for _, im in r) for r in rows)
    s = Image.new("RGB", (W, (H + 22) * len(rows)), "white")
    d = ImageDraw.Draw(s)
    y = 0
    for r in rows:
        x = 0
        for n, im in r:
            s.paste(im, (x, y + 20)); d.text((x + 4, y + 4), n, fill=(0, 0, 0)); x += im.width + 8
        y += H + 22
    s.save(b / "skin" / "showcase_sheet.png")
    print("->", b / "skin" / "showcase_sheet.png", s.size)


if __name__ == "__main__":
    bdir = Path(sys.argv[1])
    sheet(bdir) if "--sheet" in sys.argv else build(bdir)
