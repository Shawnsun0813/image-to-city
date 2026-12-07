"""M2 visual skin, step 2: project the restyled camera frames onto the whitebox UV atlases ($0, local). v2.

v2: water meshes are NOT baked (they get a flat palette material + a real-time water shader on the renderer side),
a painting-matched sky dome is added to the .glb, every baked node carries its observation mask in the standard
occlusionTexture slot (renderer: more tileable close-up detail where the bake had no direct view), and
skin/m2_env.json describes sky / water palettes and the detail layer for any engine plug-in.

  python tools/m2_skin/bake_skin.py export/<city> [--max-angle 72] [--power 6] [--erode 3] [--edge-px 3] [--legacy]

Reads export/<city>/whitebox.glb (non-overlapping UV0 per node), cameras.json (calibrated intrinsics + poses),
depth_<cam>_16.png (packed 16-bit view depth), id_<cam>.png + ids.json (object-id pass) and skin/restyle_<cam>.png.
For every texel of every visual mesh: world position -> each camera -> accepted only if
  (a) it lies inside ITS OWN object's id mask eroded by --erode px,
  (b) no nearer surface sits inside a --edge-px window around it (depth-discontinuity margin),
  (c) the view ray is within --max-angle of the surface normal (grazing views rejected).
Weight = |n.v|^--power x (pixels per metre)^--res-weight x frame-border fade (painting camera x --hero-weight).
Frequency-split fusion: low frequencies = weighted mean of all accepted views, high frequencies = the single best
(most head-on) view. Unobserved texels are filled smoothly by push-pull from observed texels of the same object;
objects never observed take their semantic-class mean, modulated by their vertex-colour value.
--legacy reproduces v0 (depth test only, |n.v|^2, nearest-texel padding, vertex-colour fallback) for comparisons.
Writes skin/whitebox_skinned.glb (skin/whitebox_skinned_v0.glb with --legacy): one baseColor texture per node,
KHR_materials_unlit, COLOR_0 removed, colliders untouched; and skin/skin_report.json (observed vs filled UV coverage,
per-camera share, cross-view consistency).
"""
import argparse
import io
import json
import struct
import sys
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "verification" / "tools"))
from glb_check import load_glb, accessor  # noqa: E402

GROUPS = ("terraces", "streets", "buildings", "landmarks", "vegetation", "context", "colliders")


def node_matrices(js):
    nodes = js.get("nodes", [])
    local = []
    for n in nodes:
        if "matrix" in n:
            local.append(np.array(n["matrix"], dtype=np.float64).reshape(4, 4).T)
            continue
        t = np.array(n.get("translation", [0, 0, 0]), dtype=np.float64)
        x, y, z, w = n.get("rotation", [0, 0, 0, 1])
        s = np.array(n.get("scale", [1, 1, 1]), dtype=np.float64)
        R = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                      [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                      [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
        M = np.eye(4)
        M[:3, :3] = R * s
        M[:3, 3] = t
        local.append(M)
    glob = [None] * len(nodes)
    parent = {}
    for i, n in enumerate(nodes):
        for c in n.get("children", []):
            parent[c] = i

    def g(i):
        if glob[i] is None:
            glob[i] = (g(parent[i]) @ local[i]) if i in parent else local[i]
        return glob[i]
    for i in range(len(nodes)):
        g(i)
    return glob, parent


def is_water(name):
    """Water surfaces are named by the M1 exporter (city.gd commits every water body as node 'Water')."""
    return name == "Water" or name.startswith("Water_") or name.startswith("water")


def is_far_terrain(name):
    """distant ridges / hill backdrop: shaded procedurally from their painting-derived vertex colours, never baked
    (low-pixel projection seams would corrupt the mountains)"""
    return name in ("Ridges", "Hill") or name.startswith("Ridge")


def is_foliage_card(js, name, mesh):
    """leaf-card foliage (alpha-clipped brush cards): never baked; keeps its own matte card material"""
    if name.endswith("_leaves"):
        return True
    for pr in mesh.get("primitives", []):
        mi = pr.get("material")
        if mi is not None and js["materials"][mi].get("alphaMode") == "MASK":
            return True
    return False


# nodes that must never be routed into the UV projection bake (glb_check.py enforces the same list)
NEVER_BAKE = ("sky", "water", "ridge", "foliage")


def group_of(js, parent, i):
    while i in parent:
        i = parent[i]
        if js["nodes"][i].get("name", "") in GROUPS:
            return js["nodes"][i]["name"]
    return "context"


def rasterize(uv_px, tri, res):
    ys, xs, ti, bs = [], [], [], []
    for k, (a, b, c) in enumerate(tri):
        A, B, C = uv_px[a], uv_px[b], uv_px[c]
        x0, y0 = np.floor(np.minimum(np.minimum(A, B), C)).astype(int)
        x1, y1 = np.ceil(np.maximum(np.maximum(A, B), C)).astype(int)
        x0, y0 = max(x0, 0), max(y0, 0)
        x1, y1 = min(x1, res - 1), min(y1, res - 1)
        d = (B[1] - C[1]) * (A[0] - C[0]) + (C[0] - B[0]) * (A[1] - C[1])
        if abs(d) < 1e-12 or x1 < x0 or y1 < y0:
            continue
        gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
        l1 = ((B[1] - C[1]) * (gx - C[0]) + (C[0] - B[0]) * (gy - C[1])) / d
        l2 = ((C[1] - A[1]) * (gx - C[0]) + (A[0] - C[0]) * (gy - C[1])) / d
        l3 = 1 - l1 - l2
        m = (l1 >= -0.02) & (l2 >= -0.02) & (l3 >= -0.02)
        if not m.any():
            cx, cy = (A + B + C) / 3
            ys.append(np.array([min(int(cy), res - 1)])); xs.append(np.array([min(int(cx), res - 1)]))
            ti.append(np.array([k])); bs.append(np.array([[1 / 3, 1 / 3, 1 / 3]]))
            continue
        ys.append((gy[m] - 0.5).astype(int)); xs.append((gx[m] - 0.5).astype(int))
        ti.append(np.full(m.sum(), k)); bs.append(np.stack([l1[m], l2[m], l3[m]], 1))
    if not ys:
        return None
    return np.concatenate(ys), np.concatenate(xs), np.concatenate(ti), np.concatenate(bs)


def bilinear(img, u, v):
    h, w = img.shape[:2]
    u = np.clip(u - 0.5, 0, w - 1.001)
    v = np.clip(v - 0.5, 0, h - 1.001)
    x0, y0 = u.astype(int), v.astype(int)
    fx, fy = (u - x0)[:, None], (v - y0)[:, None]
    return (img[y0, x0] * (1 - fx) * (1 - fy) + img[y0, x0 + 1] * fx * (1 - fy)
            + img[y0 + 1, x0] * (1 - fx) * fy + img[y0 + 1, x0 + 1] * fx * fy)


def lin_to_srgb(c):
    c = np.clip(c, 0, 1)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1 / 2.4) - 0.055)


def nblur(img, w, sigma):
    """Mask-aware Gaussian blur: unobserved texels contribute nothing."""
    num = np.stack([ndimage.gaussian_filter(img[..., k] * w, sigma) for k in range(3)], -1)
    den = ndimage.gaussian_filter(w, sigma)[..., None]
    return np.where(den > 1e-6, num / np.maximum(den, 1e-6), img)


def pushpull(img, w):
    """Smooth hole filling: average observed texels down a pyramid, fill holes from coarser levels on the way up."""
    levels = [(img * w[..., None], w.astype(np.float64))]
    while levels[-1][1].shape[0] > 1 or levels[-1][1].shape[1] > 1:
        c, ww = levels[-1]
        h, wd = ww.shape
        h2, w2 = (h + 1) // 2, (wd + 1) // 2
        cp = np.zeros((h2 * 2, w2 * 2, 3)); wp = np.zeros((h2 * 2, w2 * 2))
        cp[:h, :wd] = c; wp[:h, :wd] = ww
        levels.append((cp.reshape(h2, 2, w2, 2, 3).sum((1, 3)), wp.reshape(h2, 2, w2, 2).sum((1, 3))))
    c, ww = levels[-1]
    col = c / np.maximum(ww[..., None], 1e-9)
    for c, ww in reversed(levels[:-1]):
        h, wd = ww.shape
        up = np.repeat(np.repeat(col, 2, 0), 2, 1)[:h, :wd]
        up = ndimage.uniform_filter(up, size=(3, 3, 1))
        own = c / np.maximum(ww[..., None], 1e-9)
        a_ = np.clip(ww, 0, 1)[..., None]
        col = own * a_ + up * (1 - a_)
    return col


def add_texture(js, bin_out, samp, prim, name, png, mask_png=None):
    off = len(bin_out)
    bin_out += png
    while len(bin_out) % 4:
        bin_out.append(0)
    js["bufferViews"].append({"buffer": 0, "byteOffset": off, "byteLength": len(png)})
    js["images"].append({"bufferView": len(js["bufferViews"]) - 1, "mimeType": "image/png", "name": f"skin_{name}"})
    js["textures"].append({"sampler": samp, "source": len(js["images"]) - 1})
    js.setdefault("materials", []).append({"name": f"skin_{name}",
                                           "pbrMetallicRoughness": {"baseColorTexture": {"index": len(js["textures"]) - 1},
                                                                    "metallicFactor": 0.0, "roughnessFactor": 1.0},
                                           "extensions": {"KHR_materials_unlit": {}}})
    prim["material"] = len(js["materials"]) - 1
    prim["attributes"].pop("COLOR_0", None)
    if mask_png is not None:      # observation mask (1 = direct view) in the standard occlusionTexture slot
        mi = add_image(js, bin_out, mask_png, f"m2_obs_{name}")
        js["textures"].append({"sampler": samp, "source": mi})
        js["materials"][-1]["occlusionTexture"] = {"index": len(js["textures"]) - 1, "strength": 1.0}


def srgb_to_lin(c):
    c = np.clip(np.asarray(c, dtype=np.float64) / 255.0, 0, 1)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def add_accessor(js, bin_out, arr, ctype, atype, target=None, minmax=False):
    arr = np.ascontiguousarray(arr)
    raw = arr.tobytes()
    off = len(bin_out)
    bin_out += raw
    while len(bin_out) % 4:
        bin_out.append(0)
    bv = {"buffer": 0, "byteOffset": off, "byteLength": len(raw)}
    if target:
        bv["target"] = target
    js["bufferViews"].append(bv)
    acc = {"bufferView": len(js["bufferViews"]) - 1, "componentType": ctype, "count": int(arr.shape[0]), "type": atype}
    if minmax:
        acc["min"] = arr.min(0).tolist(); acc["max"] = arr.max(0).tolist()
    js["accessors"].append(acc)
    return len(js["accessors"]) - 1


def add_image(js, bin_out, png, name):
    off = len(bin_out)
    bin_out += png
    while len(bin_out) % 4:
        bin_out.append(0)
    js["bufferViews"].append({"buffer": 0, "byteOffset": off, "byteLength": len(png)})
    js["images"].append({"bufferView": len(js["bufferViews"]) - 1, "mimeType": "image/png", "name": name})
    return len(js["images"]) - 1


def sky_palette(city_painting, restyle_path, id_path, lut, H_axis_row=None):
    """zenith = input painting's top band; horizon = restyled sky just above the skyline in the painting view."""
    pim = np.asarray(Image.open(city_painting).convert("RGB"), dtype=np.float64)
    h = pim.shape[0]
    zen = np.median(pim[: max(2, int(h * 0.08))].reshape(-1, 3), 0)
    hor = None
    src = "painting top band (zenith) + painting 30-38 % band (horizon)"
    if restyle_path.exists() and id_path.exists() and lut is not None:
        rs = np.asarray(Image.open(restyle_path).convert("RGB"), dtype=np.float64)
        raw = np.asarray(Image.open(id_path).convert("RGB")).astype(int)
        q = np.rint((lut[raw] - 8.0) / 16.0).clip(0, 15).astype(int)
        idm = q[..., 0] + 16 * q[..., 1] + 256 * q[..., 2]
        if rs.shape[:2] != idm.shape:
            rs = np.asarray(Image.open(restyle_path).convert("RGB").resize((idm.shape[1], idm.shape[0])), dtype=np.float64)
        sky = idm == 0
        if sky.mean() > 0.03:
            rows = np.where(sky.any(1))[0]
            band = []
            hh = idm.shape[0]
            for x in range(0, idm.shape[1], 4):
                col = np.where(sky[:, x])[0]
                if len(col):
                    y1 = col.max()
                    y0 = max(0, y1 - int(hh * 0.06))
                    band.append(rs[y0:y1 + 1, x])
            if band:
                hor = np.median(np.concatenate(band), 0)
                src = "painting top band (zenith) + restyled sky just above the painting-view skyline (horizon)"
            top = sky[: max(2, int(idm.shape[0] * 0.10))]
            if top.mean() > 0.3:
                rz = np.median(rs[: max(2, int(idm.shape[0] * 0.10))][top], 0)
                zen_p = zen.copy()
                zen = 0.5 * zen_p + 0.5 * rz          # painting top band and the restyled frame's top sky, averaged
                src = ("zenith = mean(painting top band %s, restyled painting-view top sky %s); horizon = restyled sky just "
                       "above the painting-view skyline" % ([round(float(v)) for v in zen_p], [round(float(v)) for v in rz]))
    if hor is None:
        hor = np.median(pim[int(h * 0.30):int(h * 0.38)].reshape(-1, 3), 0)
    mid = zen * 0.45 + hor * 0.55
    return {"zenith": [round(float(v)) for v in zen], "mid": [round(float(v)) for v in mid],
            "horizon": [round(float(v)) for v in hor], "source": src}


def _lab(rgb):
    c = np.asarray(rgb, np.float64) / 255.0
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    xyz = (c @ np.array([[0.4124, 0.2126, 0.0193], [0.3576, 0.7152, 0.1192], [0.1805, 0.0722, 0.9505]])) / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


def _lab_to_rgb(lab):
    lab = np.asarray(lab, np.float64)
    fy = (lab[..., 0] + 16) / 116
    f = np.stack([fy + lab[..., 1] / 500, fy, fy - lab[..., 2] / 200], -1)
    xyz = np.where(f ** 3 > 0.008856, f ** 3, (f - 16 / 116) / 7.787) * np.array([0.95047, 1.0, 1.08883])
    c = xyz @ np.linalg.inv(np.array([[0.4124, 0.2126, 0.0193], [0.3576, 0.7152, 0.1192], [0.1805, 0.0722, 0.9505]]))
    c = np.where(c <= 0.0031308, 12.92 * c, 1.055 * np.clip(c, 0, None) ** (1 / 2.4) - 0.055)
    return np.clip(c * 255, 0, 255)


def diagram_water_px(bundle):
    """the ORIGINAL painting's pixels inside the diagram's water regions (spec diagram.fabric_zones kind 'water',
    painting px polygons), eroded by 1.5 % of the painting height so banks / piers / outlines stay out; None if none"""
    city = ROOT / "coldstart" / Path(bundle).name
    sp = city / "spec.json"
    pth = find_painting(bundle)
    if not sp.exists() or pth is None:
        return None
    spec = json.loads(sp.read_text(encoding="utf-8"))
    zones = [z for z in spec.get("diagram", {}).get("fabric_zones", []) if z.get("kind") == "water" and z.get("polygon_px")]
    if not zones:
        return None
    from PIL import ImageDraw
    im = Image.open(pth).convert("RGB")
    W, H = [int(v) for v in spec["painting"].get("size_px", im.size)]
    im = im.resize((W, H), Image.LANCZOS)
    m = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(m)
    for z in zones:
        d.polygon([tuple(map(float, q)) for q in z["polygon_px"]], fill=255)
    mk = ndimage.binary_erosion(np.asarray(m) > 127, iterations=max(2, int(0.015 * H)))
    px = np.asarray(im)[mk].astype(np.float64)
    return px if len(px) >= 2000 else None


PAPER_DE = 12.0     # water pixels closer than this (Lab) to the painting's paper tint are paper / pale wash, not water colour


def water_palette(cams_imgs, painting_px=None, diagram_px=None, paper_lab=None):
    """Deep / shallow / median water colours, robust in CIE Lab (per-channel medians after dropping the lightest and
    darkest 10 % = foam, outlines; with paper_lab, pixels within PAPER_DE of the paper tint are dropped first when at
    least 30 % remain - bare paper / white wash is not the water's colour). Source, in order: the ORIGINAL painting inside the diagram's water regions
    (where the painter actually drew water); the original painting under the fitted painting camera's water id mask
    (>= 2000 px; can land on banks / bridges when the fit is off); restyled pixels of every view."""
    src = "restyled views (id pass water)"
    if diagram_px is not None and len(diagram_px) >= 2000:
        a, src = np.asarray(diagram_px, float), "original painting inside the diagram water regions (Lab median)"
    elif painting_px is not None and len(painting_px) >= 2000:
        a, src = np.asarray(painting_px, float), "original painting under the painting-camera water mask"
    else:
        px = [img[m] for img, m in cams_imgs if m.any()]
        if not px:
            return None
        a = np.concatenate(px)
    lab = _lab(a)
    if paper_lab is not None:
        keep = np.linalg.norm(lab - np.asarray(paper_lab, float), axis=1) > PAPER_DE
        if keep.mean() >= 0.3:
            lab = lab[keep]
            src += f", paper tint excluded ({keep.mean() * 100:.0f}% kept)"
    L = lab[:, 0]
    p10, p25, p75, p90 = np.percentile(L, [10, 25, 75, 90])
    core = lab[(L >= p10) & (L <= p90)]
    med = _lab_to_rgb(np.median(core, 0))
    deep = _lab_to_rgb(np.median(lab[(L >= p10) & (L <= p25)], 0))
    shallow = _lab_to_rgb(np.median(lab[(L >= p75) & (L <= p90)], 0))
    return {"deep": [round(float(v)) for v in deep], "shallow": [round(float(v)) for v in shallow],
            "median": [round(float(v)) for v in med], "samples": int(len(a)), "source": src}


def add_sky_dome(js, bin_out, samp, pal, radius, e_top=30.0):
    """Inverted hemisphere (+10 deg skirt below the horizon) with an unlit vertical gradient texture.
    Painting-matched: the zenith colour (the painting's top band) is reached at e_top, the elevation of the painting
    camera's top image row, so the painting view shows the painting's own horizon-to-top sky transition."""
    e_top = float(np.clip(e_top, 12.0, 70.0))
    seg, ring = 48, 24
    pos, uv = [], []
    for j in range(ring + 1):
        e = np.radians(-10 + 100 * j / ring)
        for i in range(seg + 1):
            a = 2 * np.pi * i / seg
            pos.append([radius * np.cos(e) * np.cos(a), radius * np.sin(e), radius * np.cos(e) * np.sin(a)])
            uv.append([i / seg, 1.0 - j / ring])
    idx = []
    for j in range(ring):
        for i in range(seg):
            a0, a1 = j * (seg + 1) + i, j * (seg + 1) + i + 1
            b0, b1 = a0 + seg + 1, a1 + seg + 1
            idx += [a0, b0, a1, a1, b0, b1]
    pos = np.array(pos, np.float32); uv = np.array(uv, np.float32); idx = np.array(idx, np.uint32)
    nrm = (-pos / np.linalg.norm(pos, axis=1, keepdims=True)).astype(np.float32)
    zen, mid, hor = (np.array(pal[k], np.float64) for k in ("zenith", "mid", "horizon"))
    g = np.zeros((256, 4, 3))
    for r in range(256):
        e = -10 + 100 * (1 - r / 255.0)                          # elevation in degrees (row 0 = top)
        e_mid = e_top * 0.45
        if e <= 0:
            c = hor * (0.94 + 0.06 * (e + 10) / 10)
        elif e < e_mid:
            c = hor + (mid - hor) * (e / e_mid)
        else:
            c = mid + (zen - mid) * min((e - e_mid) / (e_top - e_mid), 1.0)
        g[r] = c
    ii = add_image(js, bin_out, png_bytes(g), "m2_sky_gradient")
    js["textures"].append({"sampler": samp, "source": ii})
    js["materials"].append({"name": "m2_sky", "doubleSided": True,
                            "pbrMetallicRoughness": {"baseColorTexture": {"index": len(js["textures"]) - 1},
                                                     "metallicFactor": 0.0, "roughnessFactor": 1.0},
                            "extensions": {"KHR_materials_unlit": {}}})
    prim = {"attributes": {"POSITION": add_accessor(js, bin_out, pos, 5126, "VEC3", 34962, True),
                           "NORMAL": add_accessor(js, bin_out, nrm, 5126, "VEC3", 34962),
                           "TEXCOORD_0": add_accessor(js, bin_out, uv, 5126, "VEC2", 34962)},
            "indices": add_accessor(js, bin_out, idx, 5125, "SCALAR", 34963), "material": len(js["materials"]) - 1}
    js["meshes"].append({"name": "m2_sky", "primitives": [prim]})
    js["nodes"].append({"name": "Sky", "mesh": len(js["meshes"]) - 1})
    # child of the existing scene root (some importers, e.g. Godot, keep only the first root node of a scene)
    root = js["scenes"][js.get("scene", 0)]["nodes"][0]
    js["nodes"][root].setdefault("children", []).append(len(js["nodes"]) - 1)


def png_bytes(tex):
    buf = io.BytesIO()
    Image.fromarray(np.clip(tex, 0, 255).astype(np.uint8)).save(buf, "PNG", optimize=True)
    return buf.getvalue()


def find_painting(bundle):
    """export/<city> -> coldstart/<city>/<painting file> (spec.json names the file)."""
    city = ROOT / "coldstart" / Path(bundle).name
    sp = city / "spec.json"
    if sp.exists():
        f = city / json.loads(sp.read_text(encoding="utf-8")).get("painting", {}).get("file", "painting.jpg")
        if f.exists():
            return f
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("bundle")
    ap.add_argument("--px-per-m", type=float, default=10.0)
    ap.add_argument("--hero-weight", type=float, default=2.0)
    ap.add_argument("--max-res", type=int, default=1024)
    ap.add_argument("--max-angle", type=float, default=72.0)
    ap.add_argument("--fallback-angle", type=float, default=85.0,
                    help="texels with no view inside --max-angle may use views up to this angle (flat ground / water seen from low eyes)")
    ap.add_argument("--power", type=float, default=6.0)
    ap.add_argument("--erode", type=int, default=3)
    ap.add_argument("--edge-px", type=int, default=3)
    ap.add_argument("--res-weight", type=float, default=2.0, help="weight views by (px per metre)^this; 0 = v0 distance falloff")
    ap.add_argument("--legacy", action="store_true")
    ap.add_argument("--sky-radius", type=float, default=1500.0)
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    bundle = Path(a.bundle)
    skin = bundle / "skin"
    cj = json.loads((bundle / "cameras.json").read_text(encoding="utf-8"))
    far = float(cj["depth"]["far_m"])
    idj = json.loads((bundle / "ids.json").read_text(encoding="utf-8")) if (bundle / "ids.json").exists() else None
    lut = np.array(idj["lut"], dtype=np.float64) if idj and len(idj.get("lut", [])) == 256 else None
    node_id = idj["nodes"] if idj else {}
    cos_min = 0.08 if a.legacy else float(np.cos(np.radians(a.max_angle)))
    cos_fb = 0.08 if a.legacy else float(np.cos(np.radians(a.fallback_angle)))
    power = 2.0 if a.legacy else a.power
    cams = []
    for c in cj["cameras"]:
        rp = skin / f"restyle_{c['name']}.png"
        dp = bundle / f"depth_{c['name']}_16.png"
        if not rp.exists() or not dp.exists():
            print(f"skip camera {c['name']} (missing restyle or depth)")
            continue
        M = np.array(c["world_from_camera"], dtype=np.float64)
        d16 = np.asarray(Image.open(dp).convert("RGB"), dtype=np.float64)
        depth = (d16[..., 0] * 256 + d16[..., 1]) / 65535.0 * far
        col = np.asarray(Image.open(rp).convert("RGB").resize((c["width"], c["height"])), dtype=np.float32)
        idmap = None
        idp = bundle / f"id_{c['name']}.png"
        if not a.legacy and idp.exists() and lut is not None:
            raw = np.asarray(Image.open(idp).convert("RGB")).astype(int)
            q = np.rint((lut[raw] - 8.0) / 16.0).clip(0, 15).astype(int)
            idmap = q[..., 0] + 16 * q[..., 1] + 256 * q[..., 2]
        dmin = depth if a.legacy else ndimage.minimum_filter(depth, size=2 * a.edge_px + 1)
        cams.append({"name": c["name"], "R": M[:3, :3], "t": M[:3, 3], "k": c["intrinsics"], "w": c["width"], "h": c["height"],
                     "depth": depth, "dmin": dmin, "img": col, "hero": c["role"] == "painting", "id": idmap, "erode": {}})
    js, binc = load_glb(bundle / "whitebox.glb")
    G, parent = node_matrices(js)
    bin_out = bytearray(binc)
    while len(bin_out) % 4:
        bin_out.append(0)
    js.setdefault("images", []); js.setdefault("textures", []); js.setdefault("samplers", [])
    js["samplers"].append({"magFilter": 9729, "minFilter": 9987, "wrapS": 33071, "wrapT": 33071})
    samp = len(js["samplers"]) - 1
    report = {"nodes": {}, "groups": {}, "camera_share": {c["name"]: 0.0 for c in cams}, "cameras": [c["name"] for c in cams]}
    spread_all, n_multi, pending, done_mesh = [], 0, [], set()
    water_prims = []
    procedural = {"ridge": [], "foliage": []}
    for ni, n in enumerate(js["nodes"]):
        name = n.get("name", str(ni))
        if "mesh" not in n or name.endswith("_col") or n["mesh"] in done_mesh:
            continue
        grp = group_of(js, parent, ni)
        if grp == "colliders":
            continue
        done_mesh.add(n["mesh"])
        if not a.legacy and is_water(name):
            water_prims.append((name, js["meshes"][n["mesh"]]["primitives"]))
            report["nodes"][name] = {"group": grp, "excluded": "water: real-time shader, not baked"}
            continue
        if not a.legacy and is_far_terrain(name):
            procedural["ridge"].append(name)
            js["materials"].append({"name": "m2_ridge", "pbrMetallicRoughness": {"baseColorFactor": [1, 1, 1, 1],
                                    "metallicFactor": 0.0, "roughnessFactor": 1.0},
                                    "extras": {"m2_role": "ridge", "shading": "vertex colour (painting palette stops) + distance haze to sky"}})
            for pr in js["meshes"][n["mesh"]]["primitives"]:
                pr["material"] = len(js["materials"]) - 1        # COLOR_0 kept
            report["nodes"][name] = {"group": grp, "excluded": "ridge: procedural, not baked"}
            continue
        if not a.legacy and is_foliage_card(js, name, js["meshes"][n["mesh"]]):
            procedural["foliage"].append(name)
            for pr in js["meshes"][n["mesh"]]["primitives"]:
                mi = pr.get("material")
                if mi is not None:
                    js["materials"][mi].setdefault("extras", {})["m2_role"] = "foliage"
            report["nodes"][name] = {"group": grp, "excluded": "foliage cards: procedural, not baked"}
            continue
        M = G[ni]
        oid = node_id.get(name)
        for prim in js["meshes"][n["mesh"]]["primitives"]:
            at = prim["attributes"]
            if "TEXCOORD_0" not in at:
                continue
            P = accessor(js, binc, at["POSITION"]).astype(np.float64)
            P = (M[:3, :3] @ P.T).T + M[:3, 3]
            uv = accessor(js, binc, at["TEXCOORD_0"]).astype(np.float64)
            idx = accessor(js, binc, prim["indices"]).ravel() if "indices" in prim else np.arange(len(P))
            tri = idx.reshape(-1, 3)
            vc = accessor(js, binc, at["COLOR_0"]).astype(np.float64)[:, :3] if "COLOR_0" in at else np.full((len(P), 3), 0.6)
            if vc.max() > 1.5:
                vc = vc / (65535.0 if vc.max() > 255 else 255.0)
            fa = np.cross(P[tri[:, 1]] - P[tri[:, 0]], P[tri[:, 2]] - P[tri[:, 0]])
            area = 0.5 * np.linalg.norm(fa, axis=1).sum()
            res = int(2 ** np.clip(np.ceil(np.log2(max(np.sqrt(area) * a.px_per_m, 32))), 5, np.log2(a.max_res)))
            fn = fa / (np.linalg.norm(fa, axis=1, keepdims=True) + 1e-12)
            r = rasterize(uv * res, tri, res)
            if r is None:
                continue
            ty, tx, ti, bary = r
            pos = P[tri[ti, 0]] * bary[:, :1] + P[tri[ti, 1]] * bary[:, 1:2] + P[tri[ti, 2]] * bary[:, 2:3]
            nrm = fn[ti]
            base = lin_to_srgb(vc[tri[ti, 0]] * bary[:, :1] + vc[tri[ti, 1]] * bary[:, 1:2] + vc[tri[ti, 2]] * bary[:, 2:3]) * 255.0
            S = len(pos)
            wsum = np.zeros(S); csum = np.zeros((S, 3)); c2sum = np.zeros((S, 3)); ncam = np.zeros(S, int)
            bestw = np.zeros(S); bestc = np.zeros((S, 3))
            fsum = np.zeros(S); fcsum = np.zeros((S, 3))
            for c in cams:
                pc = (pos - c["t"]) @ c["R"]
                z = -pc[:, 2]
                ok = z > 0.3
                k = c["k"]
                u = k["cx"] + k["fx"] * pc[:, 0] / np.where(ok, z, 1)
                v = k["cy"] - k["fy"] * pc[:, 1] / np.where(ok, z, 1)
                ok &= (u >= 0) & (u < c["w"] - 1) & (v >= 0) & (v < c["h"] - 1)
                if not ok.any():
                    continue
                okw = np.where(ok)[0]
                iu, iv = u[ok].astype(int), v[ok].astype(int)
                zz = z[ok]
                good = zz <= c["depth"][iv, iu] + 0.12 + 0.012 * zz
                if not a.legacy:
                    good &= zz - c["dmin"][iv, iu] <= 0.25 + 0.02 * zz        # (b) depth-discontinuity margin
                    if c["id"] is not None and oid is not None:              # (a) own eroded object mask
                        em = c["erode"].get(oid)
                        if em is None:
                            em = ndimage.binary_erosion(c["id"] == oid, iterations=a.erode) if a.erode > 0 else (c["id"] == oid)
                            c["erode"][oid] = em
                        good &= em[iv, iu]
                vis = okw[good]
                if len(vis) == 0:
                    continue
                vd = c["t"][None, :] - pos[vis]
                vd /= np.linalg.norm(vd, axis=1, keepdims=True) + 1e-9
                cosv = np.abs((nrm[vis] * vd).sum(1))
                bu = np.minimum(u[vis], c["w"] - u[vis]) / c["w"]
                bv = np.minimum(v[vis], c["h"] - v[vis]) / c["h"]
                fade = np.clip(np.minimum(bu, bv) / 0.06, 0.15, 1.0)
                if a.legacy or a.res_weight <= 0:
                    dist_term = 1.0 / (1.0 + (z[vis] / 80.0) ** 2)
                else:                      # resolution priority: (pixels per metre on the surface)^res_weight
                    dist_term = np.minimum(k["fy"] / np.maximum(z[vis], 0.5) / 20.0, 50.0) ** a.res_weight
                w = cosv ** power * fade * dist_term * (a.hero_weight if c["hero"] else 1.0)
                fb = (cosv < cos_min) & (cosv >= cos_fb)                       # grazing tier, used only where no head-on view
                if fb.any() and not a.legacy:
                    colf = bilinear(c["img"], u[vis[fb]], v[vis[fb]])
                    wf = w[fb]
                    fsum[vis[fb]] += wf; fcsum[vis[fb]] += colf * wf[:, None]
                w = np.where(cosv < cos_min, 0.0, w)                          # (c) grazing views rejected
                keep = w > 0
                vis, w = vis[keep], w[keep]
                if len(vis) == 0:
                    continue
                col = bilinear(c["img"], u[vis], v[vis])
                wsum[vis] += w; csum[vis] += col * w[:, None]; c2sum[vis] += col * col * w[:, None]
                ncam[vis] += 1
                better = w > bestw[vis]
                bestw[vis[better]] = w[better]; bestc[vis[better]] = col[better]
                report["camera_share"][c["name"]] += float(w.sum())
            seen = wsum > 1e-12
            out = base.copy()
            out[seen] = csum[seen] / wsum[seen, None]
            fbuse = (~seen) & (fsum > 1e-12)
            if fbuse.any():
                fc = fcsum[fbuse] / fsum[fbuse, None]
                out[fbuse] = fc
                bestc[fbuse] = fc
            seen_head = seen.copy()
            seen = seen | fbuse
            multi = ncam >= 2
            if multi.any():
                var = np.maximum(c2sum[multi] / wsum[multi, None] - out[multi] ** 2, 0)
                spread_all.append(np.sqrt(var).mean(1))
                n_multi += int(multi.sum())
            report["nodes"][name] = {"group": grp, "res": res, "texels": S, "observed": round(float(seen.mean()), 3),
                                     "observed_head_on": round(float(seen_head.mean()), 3), "filled": round(1.0 - float(seen.mean()), 3)}
            g = report["groups"].setdefault(grp, {"texels": 0, "seen": 0, "head_on": 0})
            g["texels"] += S; g["seen"] += int(seen.sum()); g["head_on"] += int(seen_head.sum())
            if a.legacy:
                tex = np.zeros((res, res, 3), np.float32)
                have = np.zeros((res, res), bool)
                tex[ty, tx] = out
                have[ty, tx] = True
                if (~have).any():
                    _, (iy, ix) = ndimage.distance_transform_edt(~have, return_indices=True)
                    tex = tex[iy, ix]
                add_texture(js, bin_out, samp, prim, name, png_bytes(tex))
                continue
            A = np.zeros((res, res, 3)); B = np.zeros((res, res, 3)); obs = np.zeros((res, res))
            A[ty[seen], tx[seen]] = out[seen]
            B[ty[seen], tx[seen]] = bestc[seen]
            obs[ty[seen], tx[seen]] = 1.0
            tex = None
            if obs.sum() > 0:
                sig = max(1.5, res / 256.0)
                fused = np.clip(nblur(A, obs, sig) + (B - nblur(B, obs, sig)), 0, 255)   # low = all views, high = best view
                tex = pushpull(fused, obs)
            inchart = np.zeros((res, res))
            inchart[ty, tx] = 1.0
            # mask = 1 observed / 0 unobserved inside the UV charts; padded outward into empty atlas space only
            mk = pushpull(np.repeat(obs[..., None], 3, -1), inchart)
            mk = ndimage.gaussian_filter(mk, (max(1.0, res / 512.0), max(1.0, res / 512.0), 0))
            pending.append({"prim": prim, "name": name, "grp": grp, "tex": tex, "res": res, "base_mean": base.mean(0),
                            "obs_mean": out[seen].mean(0) if seen.any() else None, "mask": mk * 255.0})
        print(f"{name:28s} {grp:10s} {report['nodes'].get(name, {}).get('res', '-')!s:>5} observed {report['nodes'].get(name, {}).get('observed', '-')}")
    if not a.legacy:
        cls = {}
        for it in pending:
            if it["obs_mean"] is not None:
                cls.setdefault(it["grp"], []).append((it["obs_mean"], it["base_mean"]))
        allp = [p for v in cls.values() for p in v]
        for it in pending:
            tex = it["tex"]
            if tex is None:                                   # never observed: semantic-class mean, own value kept
                pairs = cls.get(it["grp"]) or allp
                om = np.mean([p[0] for p in pairs], 0) if pairs else np.array([170.0, 160.0, 140.0])
                bm = np.mean([p[1] for p in pairs], 0) if pairs else it["base_mean"]
                kv = (it["base_mean"].mean() + 1.0) / (bm.mean() + 1.0)
                tex = np.tile(np.clip(om * kv, 0, 255), (it["res"], it["res"], 1))
                report["nodes"][it["name"]]["class_fill"] = True
            add_texture(js, bin_out, samp, it["prim"], it["name"], png_bytes(tex), png_bytes(it["mask"]))
        # water: flat palette material for any engine; the renderer plug-in replaces it with a real-time shader
        wimgs = []
        for c in cams:
            if c["id"] is None:
                continue
            wids = [node_id[nm] for nm, _ in water_prims if nm in node_id]
            if wids:
                wimgs.append((c["img"], np.isin(c["id"], wids)))
        ppx = None
        hero_c = next((c for c in cams if c.get("hero") and c["id"] is not None), None)
        pth = find_painting(bundle)
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import style_lock as _SLt
        if water_prims and hero_c is not None and pth is not None and _SLt.painting_cam_trusted(bundle):
            wids = [node_id[nm] for nm, _ in water_prims if nm in node_id]
            hh, ww = hero_c["id"].shape[:2]
            pim = np.asarray(Image.open(pth).convert("RGB").resize((ww, hh), Image.LANCZOS)).astype(np.float64)
            wm = np.isin(hero_c["id"], wids)
            from scipy import ndimage as _ndi
            wm = _ndi.binary_erosion(wm, iterations=4)          # keep clear of banks / bridge piers
            ppx = pim[wm]
        paper = None
        if water_prims and pth is not None:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            import style_lock as _SL
            paper = _SL.profile(pth).get("paper_tint_lab")
        wpal = water_palette(wimgs, ppx, diagram_water_px(bundle), paper) if water_prims else None
        for nm, prims in water_prims:
            col = srgb_to_lin(wpal["deep"]) if wpal else np.array([0.12, 0.2, 0.25])
            js["materials"].append({"name": "m2_water", "pbrMetallicRoughness": {"baseColorFactor": [float(col[0]), float(col[1]), float(col[2]), 1.0],
                                                                                "metallicFactor": 0.0, "roughnessFactor": 1.0},
                                    "extras": {"m2_role": "water", "palette": wpal}})
            for pr in prims:
                pr["material"] = len(js["materials"]) - 1
                pr["attributes"].pop("COLOR_0", None)
        city_dir = Path(cj.get("city_dir", "")) if cj.get("city_dir") else None
        painting = find_painting(bundle)
        hero = next((c for c in cj["cameras"] if c["role"] == "painting"), None)
        spal = sky_palette(painting, skin / f"restyle_{hero['name']}.png", bundle / f"id_{hero['name']}.png", lut) if (painting and hero) else \
            {"zenith": [205, 205, 200], "mid": [215, 212, 205], "horizon": [228, 222, 210], "source": "default"}
        e_top = 30.0
        if hero:
            Mh = np.array(hero["world_from_camera"], dtype=np.float64)
            kh = hero["intrinsics"]
            ray = Mh[:3, :3] @ np.array([0.0, kh["cy"] / kh["fy"], -1.0])
            e_top = float(np.degrees(np.arcsin(ray[1] / np.linalg.norm(ray))))
        spal["zenith_at_deg"] = round(e_top, 1)
        add_sky_dome(js, bin_out, samp, spal, a.sky_radius, e_top)
        env = {"schema": "image-to-city/m2-env-1", "sky": spal, "water": {"nodes": [nm for nm, _ in water_prims], "palette": wpal},
               "procedural": {"ridges": procedural["ridge"], "foliage": procedural["foliage"],
                              "rule": "never UV-baked: ridges = vertex colour + haze to sky.horizon by distance; "
                                      "foliage = alpha-clipped brush cards, vertex-colour tonal stops"},
               "detail": {"dir": "tools/m2_skin/detail", "textures": {"wall": "plaster.png", "masonry": "stone.png", "roof": "roof.png",
                                                                      "ground": "ground.png", "foliage": "foliage.png"},
                          "metres_per_tile": {"wall": 2.0, "masonry": 1.6, "roof": 1.2, "ground": 2.5, "foliage": 1.5},
                          "strength_observed": 0.15, "strength_unobserved": 0.9, "near_m": 8.0, "far_m": 45.0,
                          "rule": "albedo = baked * (1 + (detail - 0.5) * 2 * strength); strength from the occlusionTexture "
                                  "observation mask and camera distance; class from node group + world normal"},
               "mask_slot": "occlusionTexture (R = 1 where the bake had a direct view)"}
        (skin / "m2_env.json").write_text(json.dumps(env, ensure_ascii=False, indent=1), encoding="utf-8")
        report["sky"] = spal
        report["water"] = {"nodes": [nm for nm, _ in water_prims], "palette": wpal}
    for m in js.get("materials", []):     # matte lock: no metal, no gloss anywhere in the skinned bundle
        pbr = m.setdefault("pbrMetallicRoughness", {})
        pbr["metallicFactor"] = 0.0
        pbr["roughnessFactor"] = 1.0
        if "KHR_materials_specular" in m.get("extensions", {}):
            m["extensions"]["KHR_materials_specular"]["specularFactor"] = 0.0
    report["procedural"] = procedural
    js.setdefault("extensionsUsed", [])
    if "KHR_materials_unlit" not in js["extensionsUsed"]:
        js["extensionsUsed"].append("KHR_materials_unlit")
    js["buffers"][0]["byteLength"] = len(bin_out)
    jb = json.dumps(js, separators=(",", ":")).encode("utf-8")
    while len(jb) % 4:
        jb += b" "
    outname = "whitebox_skinned_v0.glb" if a.legacy else "whitebox_skinned.glb"
    with open(skin / outname, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(jb) + 8 + len(bin_out)))
        f.write(struct.pack("<II", len(jb), 0x4E4F534A)); f.write(jb)
        f.write(struct.pack("<II", len(bin_out), 0x004E4942)); f.write(bytes(bin_out))
    tot = sum(g["texels"] for g in report["groups"].values())
    report["observed_uv"] = round(sum(g["seen"] for g in report["groups"].values()) / max(tot, 1), 3)
    report["observed_head_on_uv"] = round(sum(g.get("head_on", g["seen"]) for g in report["groups"].values()) / max(tot, 1), 3)
    report["observed_grazing_fallback_uv"] = round(report["observed_uv"] - report["observed_head_on_uv"], 3)
    report["filled_uv"] = round(1.0 - report["observed_uv"], 3)
    report["fill_method"] = "nearest texel + vertex colour (v0)" if a.legacy else "push-pull within object; semantic-class mean for never-observed objects"
    report["class_filled_objects"] = sum(1 for v in report["nodes"].values() if v.get("class_fill"))
    report["params"] = {k: getattr(a, k) for k in ("max_angle", "fallback_angle", "power", "erode", "edge_px", "hero_weight", "px_per_m", "res_weight", "legacy")}
    for g in report["groups"].values():
        g["observed"] = round(g["seen"] / max(g["texels"], 1), 3)
    s = sum(report["camera_share"].values()) or 1
    report["camera_share"] = {k: round(v / s, 3) for k, v in report["camera_share"].items()}
    sp = np.concatenate(spread_all) if spread_all else np.zeros(1)
    report["cross_view"] = {"texels_seen_by_2plus": n_multi, "median_rgb_spread": round(float(np.median(sp)), 1),
                            "p90_rgb_spread": round(float(np.percentile(sp, 90)), 1)}
    report["glb"] = (skin / outname).as_posix()
    (skin / ("skin_report_v0.json" if a.legacy else "skin_report.json")).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("observed_uv", "observed_head_on_uv", "observed_grazing_fallback_uv", "filled_uv", "class_filled_objects", "camera_share", "cross_view")},
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
