"""M2 single-frame restyle probe (painting-agnostic). Costs money: run only with explicit approval.

  python verification/tools/restyle_probe.py coldstart/<city> export/<city> [--attempts 3] [--max-usd 0.9]

Inputs: export/<city>/clay_painting.png (geometry), depth_painting.png (near = white), <city>/painting.jpg (style).
Uses the project's OpenRouter image client (tools/concept_image.py). Budget gate: stop when one call costs > $0.30
or the running total would pass --max-usd. Outputs next to painting.jpg: restyle_probe_<k>.png,
restyle_probe_sheet.png, restyle_probe.json (model, usd, seconds, geometry-keep score per attempt).
Geometry-keep score: edge F1 between the clay render and the restyled frame (3 px tolerance) - a 2D proxy only.
"""
import argparse
import base64
import io
import json
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import concept_image as CI  # noqa: E402

PROMPTS = [
    "Image 1 is a grey matte clay render of a 3D city model seen from a fixed camera. Image 2 is its depth map "
    "(white = near, black = far). Image 3 is the original painting of the same place. Repaint image 1 in the style, "
    "palette and brushwork of image 3. Keep the geometry of image 1 exactly: every building, roof, terrace, stair, "
    "tree mass, hill silhouette and the skyline stay at the same position and size; same camera, same framing. "
    "Do not add, remove or move objects. Output one finished painting with the same aspect ratio as image 1.",
    "Paint over image 1 (a clay city model) so it looks like image 3 (the reference painting), as if the painter of "
    "image 3 had painted exactly the scene in image 1. Image 2 (depth, white = near) tells you what is in front. "
    "Strict rule: outlines of buildings, roofs, terraces and hills must line up with image 1 pixel for pixel; only "
    "colour, light and brush texture change. Same aspect ratio as image 1.",
    "Style transfer, geometry locked. Content = image 1 (clay render; image 2 is its depth). Style = image 3. "
    "Preserve image 1's composition and every edge; render it with image 3's colours, value structure and visible "
    "brush strokes. No new objects, no text. Same aspect ratio as image 1.",
]


def edges(img, size):
    g = img.convert("L").resize(size).filter(ImageFilter.GaussianBlur(1.2)).filter(ImageFilter.FIND_EDGES)
    a = np.asarray(g, dtype=np.float32)
    return a > np.percentile(a, 88)


def edge_f1(a_img, b_img, tol=3):
    size = (384, int(384 * a_img.height / a_img.width))
    ea, eb = edges(a_img, size), edges(b_img, size)
    k = tol * 2 + 1
    da = np.asarray(Image.fromarray(ea.astype(np.uint8) * 255).filter(ImageFilter.MaxFilter(k))) > 0
    db = np.asarray(Image.fromarray(eb.astype(np.uint8) * 255).filter(ImageFilter.MaxFilter(k))) > 0
    prec = (eb & da).sum() / max(eb.sum(), 1)
    rec = (ea & db).sum() / max(ea.sum(), 1)
    return round(float(2 * prec * rec / max(prec + rec, 1e-9)), 3), round(float(prec), 3), round(float(rec), 3)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("city")
    ap.add_argument("bundle")
    ap.add_argument("--attempts", type=int, default=3)
    ap.add_argument("--max-usd", type=float, default=0.9)
    ap.add_argument("--per-call-max", type=float, default=0.30)
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    city, bundle = Path(a.city), Path(a.bundle)
    spec = json.loads((city / "spec.json").read_text(encoding="utf-8"))
    painting = city / spec.get("painting", {}).get("file", "painting.jpg")
    clay, depth = bundle / "clay_painting.png", bundle / "depth_painting.png"
    key = CI.api_key()
    if not key:
        raise SystemExit("no OpenRouter key")
    rows = CI.image_models()
    model = CI.pick_model(rows)
    pricing = dict(rows).get(model, {})
    W, H = Image.open(clay).size
    ratio = "4:5" if abs(W / H - 0.8) < 0.06 else ("3:4" if abs(W / H - 0.75) < 0.06 else ("16:9" if W > H else "9:16"))
    log = {"model": model, "pricing": pricing, "aspect_ratio": ratio, "attempts": [], "usd": 0.0}
    outs = []
    for k in range(min(a.attempts, len(PROMPTS))):
        if log["usd"] + a.per_call_max > a.max_usd + 1e-9:
            log["stopped"] = "budget gate"
            break
        content = [{"type": "text", "text": PROMPTS[k]},
                   {"type": "text", "text": "Image 1 (clay render, geometry):"}, {"type": "image_url", "image_url": {"url": CI.data_url(str(clay), 1024)}},
                   {"type": "text", "text": "Image 2 (depth, white = near):"}, {"type": "image_url", "image_url": {"url": CI.data_url(str(depth), 1024)}},
                   {"type": "text", "text": "Image 3 (reference painting, style):"}, {"type": "image_url", "image_url": {"url": CI.data_url(str(painting), 1024)}}]
        body = {"model": model, "messages": [{"role": "user", "content": content}], "modalities": ["image", "text"],
                "image_config": {"aspect_ratio": ratio}}
        t0 = time.time()
        resp = CI.http("POST", "/chat/completions", body, key=key, timeout=600)
        usd = float((resp.get("usage") or {}).get("cost") or 0.0)
        log["usd"] = round(log["usd"] + usd, 4)
        rec = {"attempt": k + 1, "usd": round(usd, 4), "sec": round(time.time() - t0, 1), "usage": resp.get("usage")}
        msg = resp["choices"][0]["message"]
        urls = [x["image_url"]["url"] for x in msg.get("images", []) if x.get("image_url")]
        if urls:
            u = urls[0]
            raw = base64.b64decode(u.split(",", 1)[1]) if u.startswith("data:") else urllib.request.urlopen(u).read()
            im = Image.open(io.BytesIO(raw)).convert("RGB")
            p = city / f"restyle_probe_{k + 1}.png"
            im.save(p)
            f1, prec, rcl = edge_f1(Image.open(clay).convert("RGB"), im)
            rec.update(file=p.as_posix(), size=list(im.size), edge_f1=f1, edge_precision=prec, edge_recall=rcl)
            outs.append((f"restyle {k + 1}  edgeF1 {f1}", im))
        else:
            rec["error"] = (msg.get("content") or "")[:200]
        log["attempts"].append(rec)
        print(json.dumps(rec, ensure_ascii=False))
        if usd > a.per_call_max:
            log["stopped"] = f"call cost ${usd:.3f} above per-call cap"
            break
    tiles = [("original painting", Image.open(painting).convert("RGB")), ("clay (geometry)", Image.open(clay).convert("RGB")),
             ("depth", Image.open(depth).convert("RGB"))] + outs
    Ht = 520
    tiles = [(n, im.resize((int(im.width * Ht / im.height), Ht))) for n, im in tiles]
    sheet = Image.new("RGB", (sum(im.width for _, im in tiles) + 8 * (len(tiles) - 1), Ht + 24), "white")
    d = ImageDraw.Draw(sheet)
    x = 0
    for n, im in tiles:
        sheet.paste(im, (x, 24)); d.text((x + 4, 5), n, fill=(0, 0, 0)); x += im.width + 8
    sheet.save(city / "restyle_probe_sheet.png")
    (city / "restyle_probe.json").write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"total ${log['usd']:.3f}  model {model}  -> {city / 'restyle_probe_sheet.png'}")


if __name__ == "__main__":
    main()
