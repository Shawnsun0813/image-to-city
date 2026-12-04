"""M2 visual skin, step 1: restyle every calibrated camera of an M1 bundle (costs money - needs approval).

  python tools/m2_skin/restyle_views.py coldstart/<city> export/<city> [--max-usd 1.0] [--force]

Order: the painting camera first (hero), then every other camera with the hero result as an extra style anchor, so
colours of roofs / walls / trees / hills stay consistent across views. Inputs per camera: clay_view_<cam>.png
(geometry), depth_<cam>.png (near = white), the original painting. Outputs: export/<city>/skin/restyle_<cam>.png
resized to the camera's pixel size, skin/restyle_log.json (model, usd, seconds, edge F1 vs clay per view).
Budget gate: stop before a call that could pass --max-usd (assumes <= --per-call-max per call) or after a call that
cost more than --per-call-max. Existing results are kept (resume) unless --force.
"""
import argparse
import base64
import io
import json
import sys
import time
import urllib.request
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "verification" / "tools"))
import concept_image as CI  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
import style_lock as SL  # noqa: E402
from restyle_probe import edge_f1  # noqa: E402

HERO_PROMPT = ("Paint over image 1 (a clay render of a 3D city model) so it looks like image 3 (the reference painting), "
               "as if the painter of image 3 had painted exactly the scene in image 1. Image 2 (depth, white = near) tells "
               "you what is in front. Strict rule: outlines of buildings, roofs, terraces, trees and hills must line up "
               "with image 1 pixel for pixel; only colour, light and brush texture change. Do not add objects, windows, "
               "doors or arcades that are not in image 1. No text, no frame. Same aspect ratio as image 1.")
VIEW_PROMPT = ("Paint over image 1 (a clay render of a 3D city model from a new viewpoint) in the style of image 3 (the "
               "reference painting). Image 4 is the SAME city already painted in this style from another viewpoint: give "
               "every roof, wall, terrace, tree and hill the same colours and brushwork it has in image 4, so the two "
               "views look like one painted world. Keep image 4's light direction and colour temperature: lit and shadowed "
               "faces follow the shading of image 1; no new light source, sunset glow or haze. "
               "Image 2 (depth, white = near) tells you what is in front. Strict rule: "
               "outlines in image 1 stay pixel for pixel; only colour, light and brush texture change. Do not add objects, "
               "windows, doors or arcades. No text, no frame. Same aspect ratio as image 1.")


# --faithful (M2 v3): the ORIGINAL painting is the style authority. Image 4 = palette swatch extracted from the painting,
# image 5 = a close-up crop of the painting's surface (medium, ground, line work); the hero restyle (image 6) is used only
# for which object gets which colour, never for brushwork. Painting-agnostic: swatch and crop are computed per painting.
FAITHFUL_RULES = ("Match the MEDIUM of image 3 exactly, as seen in its close-up image 5: the same ground or paper showing "
                  "through, the same line work, the same amount of unpainted or sketchy surface, the same stroke size and "
                  "the same saturation and value range. Use only colours from the palette swatch image 4. Never make it "
                  "cleaner, smoother, more saturated, more contrasty or more finished than image 3; no digital-illustration "
                  "look, no gradients the painting does not have. ")
FAITHFUL_HERO = ("Paint over image 1 (a clay render of a 3D city model) so it looks like a part of image 3 (the reference "
                 "painting), as if the painter of image 3 had painted exactly the scene in image 1. Image 2 (depth, white = "
                 "near) tells you what is in front. " + FAITHFUL_RULES +
                 "Strict rule: outlines of buildings, roofs, terraces, trees and hills must line up with image 1 pixel for "
                 "pixel; only colour, light and mark-making change. Do not add objects, windows, doors or arcades that are "
                 "not in image 1. No text, no frame. Same aspect ratio as image 1.")
FAITHFUL_VIEW = ("Paint over image 1 (a clay render of a 3D city model from a new viewpoint) as if the painter of image 3 "
                 "had painted it. Image 2 (depth, white = near) tells you what is in front. " + FAITHFUL_RULES +
                 "Image 6 shows the same city from another viewpoint: use it ONLY to know which roof, wall, terrace, tree "
                 "and hill gets which colour from the swatch; take every brush mark and texture from image 3 / image 5, "
                 "not from image 6. Strict rule: outlines in image 1 stay pixel for pixel; only colour, light and "
                 "mark-making change. Do not add objects, windows, doors or arcades. No text, no frame. Same aspect "
                 "ratio as image 1.")


def palette_swatch(painting: Path, out: Path, k: int = 8) -> Path:
    """k dominant colours of the painting (inner 80 % so mounts / captions do not count), bar widths by frequency"""
    im = Image.open(painting).convert("RGB")
    w, h = im.size
    im = im.crop((int(w * 0.1), int(h * 0.1), int(w * 0.9), int(h * 0.9)))
    im.thumbnail((400, 400))
    q = im.quantize(colors=k, method=Image.Quantize.MEDIANCUT)
    pal = q.getpalette()[:3 * k]
    counts = sorted(q.getcolors(), reverse=True)
    sw = Image.new("RGB", (800, 160), (255, 255, 255))
    x, total = 0, sum(c for c, _ in counts)
    for c, idx in counts:
        wpx = max(24, round(800 * c / total))
        sw.paste(tuple(pal[3 * idx:3 * idx + 3]), (x, 0, min(800, x + wpx), 160))
        x += wpx
    sw.save(out)
    return out


def surface_crop(painting: Path, out: Path) -> Path:
    """the painting's busiest 40 % window at native resolution: shows the medium, not the composition"""
    im = Image.open(painting).convert("RGB")
    w, h = im.size
    cw, ch = int(w * 0.4), int(h * 0.4)
    g = im.convert("L").filter(__import__("PIL.ImageFilter", fromlist=["FIND_EDGES"]).FIND_EDGES)
    best, box = -1.0, (0, 0, cw, ch)
    for fx in (0.15, 0.3, 0.45):
        for fy in (0.15, 0.3, 0.45):
            b = (int(w * fx), int(h * fy), int(w * fx) + cw, int(h * fy) + ch)
            v = sum(g.crop(b).getdata()) / (cw * ch)
            if v > best:
                best, box = v, b
    im.crop(box).save(out)
    return out


def ratio_name(w, h):
    r = w / h
    for name, v in (("4:5", 0.8), ("3:4", 0.75), ("2:3", 0.667), ("1:1", 1.0), ("16:9", 1.778), ("3:2", 1.5), ("4:3", 1.333)):
        if abs(r - v) < 0.05:
            return name
    return "16:9" if r > 1 else "9:16"


# geometry gate (12-03, Delft zero-touch run): a restyle whose edges do not follow its clay render has redrawn the
# picture (e.g. copied the reference painting's composition into a bird's-eye view, sky included). Baked through the
# id / depth passes it lands on the wrong surfaces, so it is rejected and asked again once with a stricter line.
GEOM_MIN_F1 = 0.68
GEOM_MIN_PREC = 0.60
GEOM_RETRY_LINE = (" STRICT: the previous attempt did not follow image 1. Every edge, roofline, wall and the horizon must stay "
                   "exactly where image 1 has them; do not copy image 3's composition, sky or objects into this view - image 3 "
                   "only lends colour and brushwork.")


def geom_ok(f1, prec):
    return f1 >= GEOM_MIN_F1 and prec >= GEOM_MIN_PREC


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("city")
    ap.add_argument("bundle")
    ap.add_argument("--max-usd", type=float, default=1.0)
    ap.add_argument("--per-call-max", type=float, default=0.30)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--geom-retries", type=int, default=1, help="re-asks for a view that fails the geometry gate")
    ap.add_argument("--only", default="", help="comma list of camera names (the painting camera is regenerated only if named)")
    ap.add_argument("--faithful", action="store_true", help="M2 v3: original painting is the style authority (swatch + surface crop)")
    ap.add_argument("--style_lock", action="store_true",
                    help="M2 v3.1 (implies --faithful): style profile conditioning, 2 close-up brushwork crops, soft clay input, "
                         "post-restyle LAB tone lock + drift gate (rejected views go to skin/rejected_style/)")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    city, bundle = Path(a.city), Path(a.bundle)
    spec = json.loads((city / "spec.json").read_text(encoding="utf-8"))
    painting = city / spec.get("painting", {}).get("file", "painting.jpg")
    cams = json.loads((bundle / "cameras.json").read_text(encoding="utf-8"))["cameras"]
    cams = sorted(cams, key=lambda c: 0 if c["role"] == "painting" else 1)
    if a.only:
        keep = set(a.only.split(","))
        cams = [c for c in cams if c["name"] in keep or c["role"] == "painting"]
    out = bundle / "skin"
    out.mkdir(exist_ok=True)
    logp = out / "restyle_log.json"
    log = json.loads(logp.read_text(encoding="utf-8")) if logp.exists() else {"views": {}, "usd": 0.0}
    key = CI.api_key()
    if not key:
        raise SystemExit("no OpenRouter key")
    model = CI.pick_model(CI.image_models())
    log["model"] = model
    spent = 0.0
    hero = out / "restyle_painting.png"
    keep = set(a.only.split(",")) if a.only else None
    a.faithful = a.faithful or a.style_lock
    if a.style_lock:
        prof, _ = SL.city_profile(city)
        prof["flat_clay"] = SL.wants_flat_clay(prof)
        prof["prompt_conditioning"] = SL.style_prompt(prof)
        (out / "style_profile.json").write_text(json.dumps(prof, indent=1, ensure_ascii=False), encoding="utf-8")
        bw = []
        for i, im in enumerate(SL.brushwork_crops(painting), 1):
            im.save(out / f"brushwork_{i}.png")
            bw.append(out / f"brushwork_{i}.png")
        (out / "restyle_raw").mkdir(exist_ok=True)
        (out / "rejected_style").mkdir(exist_ok=True)
        log["mode"] = "style_lock"
    if a.faithful:
        swatch = palette_swatch(painting, out / "palette_swatch.png")
        crop = surface_crop(painting, out / "painting_surface.png")
        log["mode"] = log.get("mode") if a.style_lock else "faithful"
    (out / "rejected_geometry").mkdir(exist_ok=True)
    queue = [(c, 0) for c in cams]
    while queue:
        c, attempt = queue.pop(0)
        name = c["name"]
        dst = out / f"restyle_{name}.png"
        if keep is not None and name not in keep and dst.exists():
            continue
        if dst.exists() and not a.force and attempt == 0:
            print(f"{name}: kept existing")
            continue
        if spent + a.per_call_max > a.max_usd + 1e-9:
            log["stopped"] = f"budget gate before {name}"
            print(log["stopped"])
            break
        clay = bundle / f"clay_view_{name}.png"
        depth = bundle / f"depth_{name}.png"
        is_hero = c["role"] == "painting"
        prompt = (FAITHFUL_HERO if is_hero else FAITHFUL_VIEW) if a.faithful else (HERO_PROMPT if is_hero else VIEW_PROMPT)
        if attempt:
            prompt += GEOM_RETRY_LINE
        clay_in = clay
        if a.style_lock:
            prompt += " " + prof["prompt_conditioning"]
            flat = bundle / f"clay_flat_view_{name}.png"
            if prof["flat_clay"] and flat.exists():   # little shading in the source: ambient clay + contours
                clay_in = bundle / f"flatc_clay_view_{name}.png"
                ids = bundle / f"id_{name}.png"
                SL.flat_clay(Image.open(flat), Image.open(ids) if ids.exists() else None).save(clay_in)
            else:
                clay_in = bundle / f"soft_clay_view_{name}.png"
                SL.soft_clay(Image.open(clay)).save(clay_in)
        content = [{"type": "text", "text": prompt},
                   {"type": "text", "text": "Image 1 (clay render, geometry):"}, {"type": "image_url", "image_url": {"url": CI.data_url(str(clay_in), 1024)}},
                   {"type": "text", "text": "Image 2 (depth):"}, {"type": "image_url", "image_url": {"url": CI.data_url(str(depth), 1024)}},
                   {"type": "text", "text": "Image 3 (reference painting):"}, {"type": "image_url", "image_url": {"url": CI.data_url(str(painting), 1024)}}]
        if a.faithful:
            content += [{"type": "text", "text": "Image 4 (palette swatch of image 3, bar width = how much of each colour):"},
                        {"type": "image_url", "image_url": {"url": CI.data_url(str(swatch), 800)}},
                        {"type": "text", "text": "Image 5 (close-up of image 3's surface: medium, ground, line work):"},
                        {"type": "image_url", "image_url": {"url": CI.data_url(str(bw[0] if a.style_lock else crop), 1024)}}]
            if a.style_lock and len(bw) > 1:
                content += [{"type": "text", "text": "Image 5b (a second close-up of image 3's brushwork, same scale):"},
                            {"type": "image_url", "image_url": {"url": CI.data_url(str(bw[1]), 1024)}}]
        if not is_hero:
            hero_ref = hero if hero.exists() else out / "rejected_geometry" / hero.name   # colour reference only
            if not hero_ref.exists():
                raise SystemExit("hero (painting camera) restyle missing")
            label = "Image 6 (same city, other viewpoint - colour per object only):" if a.faithful else                 "Image 4 (same city, already painted in the target style):"
            content += [{"type": "text", "text": label},
                        {"type": "image_url", "image_url": {"url": CI.data_url(str(hero_ref), 1024)}}]
        body = {"model": model, "messages": [{"role": "user", "content": content}], "modalities": ["image", "text"],
                "image_config": {"aspect_ratio": ratio_name(c["width"], c["height"])}}
        t0 = time.time()
        resp = CI.http("POST", "/chat/completions", body, key=key, timeout=600)
        usd = float((resp.get("usage") or {}).get("cost") or 0.0)
        spent += usd
        log["usd"] = round(log.get("usd", 0.0) + usd, 4)
        msg = resp["choices"][0]["message"]
        urls = [x["image_url"]["url"] for x in msg.get("images", []) if x.get("image_url")]
        rec = {"usd": round(usd, 4), "sec": round(time.time() - t0, 1)}
        if urls:
            u = urls[0]
            raw = base64.b64decode(u.split(",", 1)[1]) if u.startswith("data:") else urllib.request.urlopen(u).read()
            im = Image.open(io.BytesIO(raw)).convert("RGB")
            rec["model_size"] = list(im.size)
            im = im.resize((int(c["width"]), int(c["height"])), Image.LANCZOS)
            if a.style_lock:
                im.save(out / "restyle_raw" / dst.name)
                locked = SL.tone_lock(im, prof)
                g = SL.gate(im, prof, locked=locked)
                rec["gate"] = {"ok": g["ok"], "why": g["why"], "raw": g["raw"], "locked": g["locked"]}
                if g["ok"]:
                    locked.save(dst)
                else:
                    locked.save(out / "rejected_style" / dst.name)
                    if dst.exists():
                        dst.replace(out / "rejected_style" / ("previous_" + dst.name))   # never bake a stale view
                im = locked
            else:
                im.save(dst)
            f1, prec, rcl = edge_f1(Image.open(clay).convert("RGB"), im)
            rec.update(file=dst.name, edge_f1=f1, edge_precision=prec, edge_recall=rcl, attempt=attempt + 1)
            if not geom_ok(f1, prec) and dst.exists():
                dst.replace(out / "rejected_geometry" / dst.name)              # never bake a view that does not line up
                rec["geometry_gate"] = f"REJECTED: edge F1 {f1} (min {GEOM_MIN_F1}) / precision {prec} (min {GEOM_MIN_PREC})"
                if attempt < a.geom_retries:
                    queue.insert(0, (c, attempt + 1))
            elif not geom_ok(f1, prec):
                rec["geometry_gate"] = f"REJECTED: edge F1 {f1} / precision {prec}"
            else:
                rec["geometry_gate"] = "PASS"
                stale = out / "rejected_geometry" / dst.name
                if stale.exists():
                    stale.replace(out / "rejected_geometry" / ("previous_" + dst.name))
        else:
            rec["error"] = (msg.get("content") or "")[:200]
        log["views"][name] = rec
        logp.write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
        print(name, json.dumps(rec, ensure_ascii=False))
        if usd > a.per_call_max:
            log["stopped"] = f"{name} cost ${usd:.3f} above per-call cap"
            break
    logp.write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"this run ${spent:.3f}  ledger total ${log['usd']:.3f}  model {model}")


if __name__ == "__main__":
    main()
