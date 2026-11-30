"""Painted texture pack for the coldstart painting layer (painting-agnostic).

For any city folder with a painting, generates four seamless painterly swatch atlases matched to THAT painting's
palette and brushwork, using the painting itself as the visual reference (image model via OpenRouter, the same
route as the harbour-city facade textures, tools/concept_image.py):

  wall.png     3 variants  plaster / masonry wall surface with soft brushwork (openings are geometry, not texture)
  roof.png     3 variants  roof surfaces in 3 tonal steps, muted brushwork, never one flat saturated colour
  ground.png   3 variants  earth / dry grass / rock strokes for terrain and hillside
  foliage.png  3 variants  foliage brush masses in 3 tones: light, mid, deep (picked by the crown's colour value)

Each model call returns a 2x2 grid; the first three cells become the atlas (3 x 512 px, seamless by offset +
feathered cross blend). Every texture is tagged 新增设计 with model and cost in <city>/textures/textures.json.
If the API is unavailable the pack falls back to swatches cut from the painting itself (zero cost).

  python coldstart/tools/texture_pack.py coldstart/<city> [--max-usd 1.5] [--offline]
"""
import argparse, base64, io, json, os, sys, time
from pathlib import Path
import numpy as np
from PIL import Image, ImageFilter

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "tools"))
TILE = 512

CLASSES = {
    "wall": "plain house wall surfaces (lime plaster or masonry), seen straight on, filling each square edge to edge; "
            "no doors, no windows, no roof, no sky; three cells in slightly different wall tones, one cell a weathered variant",
    "roof": "roof surfaces seen straight on (tiles or thatch as the reference painting shows roofs), filling each square; "
            "cells go from lighter to darker roof tone; muted, broken colour, never one flat saturated colour",
    "ground": "open ground seen from above: cell 1 bare earth / path, cell 2 dry grass and low scrub, cell 3 rock and stony slope, "
              "cell 4 mixed; filling each square",
    "foliage": "dense tree foliage masses filling each square edge to edge (leaf clusters as brush strokes, no sky, no trunks): "
               "cell 1 light sunlit foliage, cell 2 mid green, cell 3 deep dark shaded foliage, cell 4 mixed",
}

PROMPT = ("You are making painterly texture swatches for a 3D scene that must look painted by the same hand as the reference painting. "
          "Output ONE square image split into a 2x2 grid of four square swatches (no borders, no gutters, no text). "
          "Subject of every swatch: {subject}. Each swatch must be flat-on (no perspective, no horizon, no lighting gradient across "
          "the square) and must tile seamlessly, so keep detail evenly spread to the edges. Match the reference painting's palette, "
          "value range and brushwork exactly: use its own strokes, paper/canvas texture and colour temperature; do not invent new colours.")


def painting_path(city: Path):
    spec = json.loads((city / "spec.json").read_text(encoding="utf-8"))
    return city / spec.get("painting", {}).get("file", "painting.jpg")


def make_seamless(im: Image.Image, feather=0.18) -> Image.Image:
    """Offset by half and feather the original back over the central seam cross."""
    a = np.asarray(im.convert("RGB"), dtype=np.float32)
    h, w = a.shape[:2]
    b = np.roll(np.roll(a, h // 2, 0), w // 2, 1)
    yy, xx = np.mgrid[0:h, 0:w]
    dy = np.abs(yy - h / 2) / (h * feather); dx = np.abs(xx - w / 2) / (w * feather)
    m = np.clip(1.0 - np.minimum(dx, dy), 0, 1)[..., None]        # 1 on the seam cross, 0 away from it
    m = np.asarray(Image.fromarray((m[..., 0] * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(w * 0.02)), dtype=np.float32)[..., None] / 255
    out = b * (1 - m) + a * m
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))


def split_grid(img: Image.Image):
    w, h = img.size
    cells = []
    for j in range(2):
        for i in range(2):
            c = img.crop((int(i * w / 2 + w * 0.025), int(j * h / 2 + h * 0.025), int((i + 1) * w / 2 - w * 0.025), int((j + 1) * h / 2 - h * 0.025)))
            cells.append(make_seamless(c.resize((TILE, TILE), Image.Resampling.LANCZOS)))
    return cells


def atlas(cells):
    a = Image.new("RGB", (TILE * 3, TILE))
    for k in range(3):
        a.paste(cells[k], (k * TILE, 0))
    return a


def lum_mean(im):
    """Mean luminance in LINEAR light (what the shader compares against after sRGB decoding)."""
    a = (np.asarray(im, dtype=np.float32) / 255.0) ** 2.2
    return float((a[..., 0] * 0.2126 + a[..., 1] * 0.7152 + a[..., 2] * 0.0722).mean())


def offline_cells(painting: Path, cls: str):
    """Zero-cost fallback: swatches cut from the painting where its colours suit the class."""
    im = Image.open(painting).convert("RGB")
    a = np.asarray(im, dtype=np.float32) / 255
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
    score = {"foliage": g - (r + b) / 2, "roof": r - (g + b) / 2, "wall": -np.abs(r - g) - np.abs(lum - 0.65),
             "ground": -np.abs(lum - 0.6) - np.abs(g - r)}[cls]
    H, W = lum.shape
    s = max(32, min(H, W) // 8)
    best = []
    for y in range(0, H - s, s // 2):
        for x in range(0, W - s, s // 2):
            best.append((float(score[y:y + s, x:x + s].mean()), x, y))
    best.sort(reverse=True)
    cells = []
    for _, x, y in best[:12:3][:4]:
        cells.append(make_seamless(im.crop((x, y, x + s, y + s)).resize((TILE, TILE), Image.Resampling.LANCZOS)))
    while len(cells) < 4:
        cells.append(cells[-1])
    if cls == "foliage":
        cells.sort(key=lum_mean, reverse=True)
    return cells


def shadow_tint(painting: Path):
    """Cool shadow hue of the painting: coolest 30 % of its coloured darks (p5-p25 luminance), brought to mid value: #hex."""
    a = np.asarray(Image.open(painting).convert("RGB").resize((400, 400)), dtype=np.float32) / 255
    lum = a @ np.array([0.2126, 0.7152, 0.0722])
    lo, hi = np.percentile(lum, 5), np.percentile(lum, 25)
    m = (lum >= lo) & (lum <= hi) & ((a.max(-1) - a.min(-1)) > 0.04)
    px = a[m]
    if len(px) > 50:   # the coolest 30 % of the coloured darks (largest blue-minus-red): the painting's cool shadow hue
        cool = px[np.argsort(px[:, 2] - px[:, 0])[-max(1, len(px) * 3 // 10):]]
        c = cool.mean(0)
    else:
        c = np.array([0.45, 0.47, 0.55])
    c = np.clip(c * (0.5 / max(float(c @ np.array([0.2126, 0.7152, 0.0722])), 1e-3)), 0, 1)
    return "#%02x%02x%02x" % tuple(int(v * 255) for v in c)


def generate(city: Path, max_usd=1.5, offline=False):
    import concept_image as CI
    city = Path(city)
    out = city / "textures"
    out.mkdir(exist_ok=True)
    painting = painting_path(city)
    manifest = {"schema": "texture_pack/1", "provenance": "新增设计", "reference": painting.name, "classes": {}, "usd": 0.0}
    key = None if offline else CI.api_key()
    model = None
    if key:
        model = CI.pick_model(CI.image_models())
    for cls, subject in CLASSES.items():
        cells, src, usd = None, "offline_painting_patches", 0.0
        if key and model and manifest["usd"] < max_usd:
            content = [{"type": "text", "text": PROMPT.format(subject=subject)},
                       {"type": "text", "text": "Reference painting (match its palette and brushwork):"},
                       {"type": "image_url", "image_url": {"url": CI.data_url(str(painting), 1024)}}]
            body = {"model": model, "messages": [{"role": "user", "content": content}], "modalities": ["image", "text"],
                    "image_config": {"aspect_ratio": "1:1"}}
            try:
                t0 = time.time()
                resp = CI.http("POST", "/chat/completions", body, key=key, timeout=600)
                msg = resp["choices"][0]["message"]
                urls = [x["image_url"]["url"] for x in msg.get("images", []) if x.get("image_url")]
                if urls:
                    u = urls[0]
                    raw = base64.b64decode(u.split(",", 1)[1]) if u.startswith("data:") else __import__("urllib.request").request.urlopen(u).read()
                    grid = Image.open(io.BytesIO(raw)).convert("RGB")
                    grid.save(out / f"{cls}_raw.png")
                    cells = split_grid(grid)
                    usd = float((resp.get("usage") or {}).get("cost") or 0.0)
                    src = f"{model} ({time.time() - t0:.0f}s)"
            except SystemExit as e:
                print(f"[texture_pack] {cls}: API failed ({str(e)[:120]}) -> offline fallback")
            except Exception as e:
                print(f"[texture_pack] {cls}: {type(e).__name__} -> offline fallback")
        if cells is None:
            cells = offline_cells(painting, cls)
        if cls == "foliage":
            cells = sorted(cells[:3], key=lum_mean, reverse=True) + cells[3:]   # variant 0 light, 1 mid, 2 deep
        at = atlas(cells)
        at.save(out / f"{cls}.png")
        manifest["classes"][cls] = {"file": f"textures/{cls}.png", "variants": 3, "tile_px": TILE, "source": src, "usd": round(usd, 4),
                                    "lum_mean": [round(lum_mean(c), 4) for c in cells[:3]]}
        manifest["usd"] = round(manifest["usd"] + usd, 4)
        print(f"[texture_pack] {cls}: {src}  ${usd:.3f}  lum {manifest['classes'][cls]['lum_mean']}")
    manifest["shadow_tint_suggest"] = shadow_tint(painting)
    (out / "textures.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[texture_pack] total ${manifest['usd']:.3f} -> {out}")
    return manifest


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("city")
    ap.add_argument("--max-usd", type=float, default=1.5)
    ap.add_argument("--offline", action="store_true")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    generate(Path(a.city), a.max_usd, a.offline)


if __name__ == "__main__":
    main()
