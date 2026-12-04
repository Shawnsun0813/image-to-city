"""Painting-agnostic style lock for M2 restyles: profile -> conditioning -> tone lock -> drift gate ($0, deterministic).

Everything is measured from the city's own painting; no painting, artist or style name appears anywhere.

  profile(painting)                  luminance / chroma percentiles, paper-ground tint, ink-outline density
  style_prompt(profile)              text conditioning appended to every street restyle prompt
  brushwork_crops(painting, n=2)     the n most textured windows of the painting, zoomed 2.5x (close-scale brushwork)
  soft_clay(img)                     lift dark crevices / soften shading of a clay render before it is sent to the model
  tone_lock(img, profile)            LAB luminance-percentile + chroma + tint alignment, shadows never below profile p5
  wants_flat_clay(profile)           source has a narrow value range and no dark masses -> condition on flat clay
  flat_clay(img, ids)                ambient-lit clay (no cast shadows) lifted to a paper value + thin contour lines
  drift(img, profile) / gate(...)    numeric style-drift report and accept / reject before UV baking
                                     (incl. dark mass: biggest connected area below the painting's p5 + margin, and
                                     warm / neutral balance of the lit building surfaces when an id pass is available)
  warm_neutral(lab, mask)            grey share / warm share / warm b* of lit surfaces (optionally one mask)
  object_ids(bundle, cam, groups)    per-pixel object id + the codes of the buildings / landmarks (id pass, glb groups)
  building_profile(painting, bundle) warm_neutral of the painting's own pixels under the painting camera's buildings

CLI:
  python tools/m2_skin/style_lock.py gate coldstart/<city> <img> [<img> ...]   # print the gate verdict per image
  python tools/m2_skin/style_lock.py lock coldstart/<city> <img> [...]         # tone-lock in place (raw kept in restyle_raw/)
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter
from scipy import ndimage as ndi

# ---------------------------------------------------------------- colour helpers


def srgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    c = np.asarray(rgb, np.float64) / 255.0
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    M = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = c @ M.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


def lab_to_srgb(lab: np.ndarray) -> np.ndarray:
    fy = (lab[..., 0] + 16) / 116
    fx, fz = fy + lab[..., 1] / 500, fy - lab[..., 2] / 200
    f = np.stack([fx, fy, fz], -1)
    xyz = np.where(f > 0.2069, f ** 3, (f - 16 / 116) / 7.787) * np.array([0.95047, 1.0, 1.08883])
    Mi = np.array([[3.2406, -1.5372, -0.4986], [-0.9689, 1.8758, 0.0415], [0.0557, -0.2040, 1.0570]])
    c = np.clip(xyz @ Mi.T, 0, 1)
    c = np.where(c <= 0.0031308, 12.92 * c, 1.055 * c ** (1 / 2.4) - 0.055)
    return np.clip(c * 255 + 0.5, 0, 255).astype(np.uint8)


def _inner(im: Image.Image, frac: float = 0.1) -> Image.Image:
    w, h = im.size
    return im.crop((int(w * frac), int(h * frac), int(w * (1 - frac)), int(h * (1 - frac))))


def _grad(L: np.ndarray) -> np.ndarray:
    gy, gx = np.gradient(L)
    return np.hypot(gx, gy)


def dark_edge_ratio(lab: np.ndarray, dark_L: float = 35.0, grad_thr: float = 12.0) -> float:
    """share of pixels that are both dark (L < dark_L) and on a strong luminance edge: ink / pen / marker outlines.
    Absolute thresholds (L units per pixel at ~512 px wide) so painting and restyle are measured on one scale."""
    L = lab[..., 0]
    return float(((L < dark_L) & (_grad(L) > grad_thr)).mean())


def _work_lab(im: Image.Image, width: int = 512) -> np.ndarray:
    im = im.convert("RGB")
    if im.width != width:
        im = im.resize((width, max(1, round(im.height * width / im.width))), Image.LANCZOS)
    return srgb_to_lab(np.asarray(im))


# ---------------------------------------------------------------- 1. profile

INK_RATIO = 0.004   # dark-edge share above which a painting is treated as outlined (keylines / pen)


DARK_MARGIN = 5.0   # L units above the painting's own p5 that still count as "dark mass"


def dark_blob(L: np.ndarray, thr: float) -> float:
    """share of the frame covered by the single biggest connected region darker than thr; thin lines / hatching are
    removed first (2-step opening) so only solid dark planes (shadow walls, black voids) count"""
    m = ndi.binary_opening(L < thr, iterations=2)
    lab, n = ndi.label(m)
    return float(np.bincount(lab.ravel())[1:].max() / m.size) if n else 0.0


def warm_neutral(lab: np.ndarray, mask: np.ndarray | None = None, light_L: float = 45.0) -> dict:
    """colour temperature of the lit surfaces (L > light_L, i.e. paper / walls / roofs, not lines or shadow):
    neutral_share = share with chroma C < 10 (grey); warm_share = share with C >= 10 on the yellow-red side
    (b* > 0 and a* > -b*/2); warm_b = mean b* of the warm ones. mask limits it to e.g. one object's pixels."""
    L, a, b = lab[..., 0], lab[..., 1], lab[..., 2]
    m = L > light_L
    if mask is not None:
        m &= mask
    n = int(m.sum())
    if n < 50:
        return {"n": n, "neutral_share": None, "warm_share": None, "warm_b": None}
    C = np.hypot(a[m], b[m])
    warm = (C >= 10) & (b[m] > 0) & (a[m] > -0.5 * b[m])
    return {"n": n, "neutral_share": round(float((C < 10).mean()), 4), "warm_share": round(float(warm.mean()), 4),
            "warm_b": round(float(b[m][warm].mean()), 2) if warm.any() else None}


OBJECT_GROUPS = ("buildings", "landmarks")


def _glb_groups(glb: Path) -> dict:
    """node name -> top-level group name (the bundle glb's group nodes), from the GLB JSON chunk only"""
    import struct
    raw = glb.read_bytes()
    n = struct.unpack_from("<I", raw, 12)[0]
    js = json.loads(raw[20:20 + n])
    nodes = js.get("nodes", [])
    parent = {c: i for i, nd in enumerate(nodes) for c in nd.get("children", [])}
    out = {}
    for i, nd in enumerate(nodes):
        j, g = i, None
        while j in parent:
            j = parent[j]
            if nodes[j].get("name") in ("terraces", "streets", "buildings", "landmarks", "vegetation", "context", "colliders"):
                g = nodes[j]["name"]
                break
        out[nd.get("name", str(i))] = g or "context"
    return out


def object_ids(bundle: Path, cam: str, groups=OBJECT_GROUPS):
    """(code map HxW, {code: node name} of the wanted groups) for a bundle camera, or (None, {}) if no id pass.
    Looks in <bundle>/id_<cam>.png + ids.json, then <bundle>/skin/street/id_<cam>.png + ids_extra.json."""
    bundle = Path(bundle)
    for idp, idj in ((bundle / f"id_{cam}.png", bundle / "ids.json"),
                     (bundle / "skin" / "street" / f"id_{cam}.png", bundle / "skin" / "street" / "ids_extra.json")):
        if idp.exists() and idj.exists():
            J = json.loads(idj.read_text(encoding="utf-8"))
            lut = np.array(J["lut"], float)
            raw = np.asarray(Image.open(idp).convert("RGB")).astype(int)
            q = np.rint((lut[raw] - 8.0) / 16.0).clip(0, 15).astype(int)
            codes = q[..., 0] + 16 * q[..., 1] + 256 * q[..., 2]
            grp = _glb_groups(bundle / "whitebox.glb") if (bundle / "whitebox.glb").exists() else {}
            want = {int(v): k for k, v in J["nodes"].items() if grp.get(k) in groups}
            return codes, want
    return None, {}


def object_mask(bundle: Path, cam: str, size=None, erode: int = 2) -> np.ndarray | None:
    """boolean mask of the building / landmark pixels of a bundle camera (eroded), resized to size=(w, h) if given"""
    if bundle is None:
        return None
    codes, want = object_ids(bundle, cam)
    if codes is None or not want:
        return None
    m = np.isin(codes, list(want))
    if size is not None and (m.shape[1], m.shape[0]) != tuple(size):
        m = np.asarray(Image.fromarray(m.astype(np.uint8) * 255).resize(tuple(size), Image.NEAREST)) > 127
    return ndi.binary_erosion(m, iterations=erode) if erode else m


def painting_cam_trusted(bundle: Path) -> bool:
    """True when the bundle's painting camera was actually fitted to the painting (coldstart/<city>/build/layout.json
    camera.fitted). An unfitted camera (too few anchors -> initial guess) does not line up with the painting, so the
    painting's pixels must never be read through its masks (they land on sky, water or paper instead)."""
    lay = Path(__file__).resolve().parents[2] / "coldstart" / Path(bundle).name / "build" / "layout.json"
    try:
        return bool(json.loads(lay.read_text(encoding="utf-8")).get("camera", {}).get("fitted"))
    except Exception:
        return False


def building_profile(painting, bundle: Path, cam: str = "painting") -> dict:
    """warm / neutral balance of the painting's own pixels where the fitted painting camera sees buildings
    (empty when the painting camera is not fitted - see painting_cam_trusted)"""
    if not painting_cam_trusted(bundle):
        return {}
    im = (painting if isinstance(painting, Image.Image) else Image.open(painting)).convert("RGB")
    codes, _ = object_ids(bundle, cam)
    if codes is None:
        return {}
    im = im.resize((codes.shape[1], codes.shape[0]), Image.LANCZOS)
    m = object_mask(bundle, cam, erode=4)
    if m is None or m.sum() < 2000:
        return {}
    w = warm_neutral(srgb_to_lab(np.asarray(im)), m)
    return {"bld_" + k: v for k, v in w.items()}


def profile(painting) -> dict:
    im = painting if isinstance(painting, Image.Image) else Image.open(painting)
    lab = _work_lab(_inner(im.convert("RGB")))
    L, a, b = lab[..., 0], lab[..., 1], lab[..., 2]
    C = np.hypot(a, b)
    paper = (L >= np.percentile(L, 80)) & (C <= np.percentile(C, 50))
    if paper.sum() < 50:
        paper = L >= np.percentile(L, 90)
    tint_lab = lab[paper].mean(0)
    tint_rgb = lab_to_srgb(tint_lab[None, None, :])[0, 0].tolist()
    der = dark_edge_ratio(lab)
    return {
        "L_p5": round(float(np.percentile(L, 5)), 2), "L_p50": round(float(np.percentile(L, 50)), 2),
        "L_p95": round(float(np.percentile(L, 95)), 2), "L_mean": round(float(L.mean()), 2), "L_std": round(float(L.std()), 2),
        "C_p50": round(float(np.percentile(C, 50)), 2), "C_p90": round(float(np.percentile(C, 90)), 2),
        "a_mean": round(float(a.mean()), 2), "b_mean": round(float(b.mean()), 2),
        "dark_pct": round(float((L < 25).mean()), 4),
        "paper_tint_rgb": [int(v) for v in tint_rgb], "paper_tint_lab": [round(float(v), 2) for v in tint_lab],
        "dark_edge_ratio": round(der, 5), "has_ink_outlines": bool(der >= INK_RATIO),
        "ink_threshold": INK_RATIO,
        "dark_blob_max": round(dark_blob(L, float(np.percentile(L, 5)) + DARK_MARGIN), 4),
        **{k: v for k, v in warm_neutral(lab).items() if k != "n"},
    }


def style_prompt(p: dict) -> str:
    """conditioning text built only from measured numbers / booleans"""
    lo, hi = p["L_p5"], p["L_p95"]
    t = ("Tone and contrast rule: keep the value range of image 3 - its darkest marks are only as dark as a mid-dark "
         f"(no area darker than about {lo:.0f}% lightness) and its lights about {hi:.0f}%; shadows stay soft and "
         "translucent, never black. Saturation stays as low as image 3's. Never use architectural marker hatching, "
         "hard digital cel-shading, comic or anime rendering, or invented high-contrast cast shadows. ")
    if p["has_ink_outlines"]:
        t += ("Outlines: image 3 has thin outlines; draw lines only with the same thin, low-contrast weight and colour "
              "as image 3's lines, never thick or pure black. ")
    else:
        t += ("Outlines: image 3 has NO dark ink or pen outlines; do not draw dark lines around building edges, roofs "
              "or windows - forms are separated by colour patches and loose strokes only. ")
    if wants_flat_clay(p):
        t += ("Light: image 3 is evenly lit - no cast shadows and no shadow side; every face of a building keeps its "
              "own local colour at the same value, never a dark wall or a dark roof underside. ")
    return t


# ---------------------------------------------------------------- 2. close-up brushwork crops


def _entropy(g: np.ndarray) -> float:
    h, _ = np.histogram(g, bins=32, range=(0, 255))
    p = h[h > 0] / h.sum()
    return float(-(p * np.log2(p)).sum())


def brushwork_crops(painting, n: int = 2, zoom: float = 2.5, out_px: int = 1024) -> list:
    """n non-overlapping windows (side = short side / zoom) with the highest texture entropy x edge energy inside the
    inner 85 % (no mounts, captions, blank sky), upscaled to out_px: what the brushwork looks like at close range"""
    im = (painting if isinstance(painting, Image.Image) else Image.open(painting)).convert("RGB")
    W, H = im.size
    side = int(min(W, H) / zoom)
    g = np.asarray(im.convert("L"), np.float64)
    gm = _grad(g)
    x0, x1, y0, y1 = int(W * 0.075), int(W * 0.925) - side, int(H * 0.075), int(H * 0.925) - side
    cands = []
    for y in np.linspace(y0, max(y0, y1), 7).astype(int):
        for x in np.linspace(x0, max(x0, x1), 7).astype(int):
            win = g[y:y + side, x:x + side]
            score = _entropy(win) * float(gm[y:y + side, x:x + side].mean())
            cands.append((score, x, y))
    cands.sort(reverse=True)
    picked = []
    for s, x, y in cands:
        if all(abs(x - px) >= side * 0.8 or abs(y - py) >= side * 0.8 for _, px, py in picked):
            picked.append((s, x, y))
        if len(picked) == n:
            break
    return [im.crop((x, y, x + side, y + side)).resize((out_px, out_px), Image.LANCZOS) for _, x, y in picked]


# ---------------------------------------------------------------- 3. soft clay


def soft_clay(img: Image.Image, floor: float = 0.45, gamma: float = 0.8, blur: float = 1.2) -> Image.Image:
    """value v in [0, 1] -> floor + (1 - floor) * v^gamma: crevices become a gentle mid-grey, light faces stay light;
    a slight blur softens razor box edges (outlines stay where they are)"""
    a = np.asarray(img.convert("RGB"), np.float64) / 255.0
    v = floor + (1 - floor) * np.power(a, gamma)
    out = Image.fromarray(np.clip(v * 255 + 0.5, 0, 255).astype(np.uint8))
    return out.filter(ImageFilter.GaussianBlur(blur)) if blur > 0 else out


# Flat-light conditioning. A source with a narrow value range and almost no dark mass has no lit-vs-shadow faces; a
# shaded clay (even a softened one) still hands the model one light and one dark face per volume, which it copies.
# NOTE: thresholds chosen while looking at two paintings (12-02: L_std 12.1 / dark 0.8 % -> flat; 19.8 / 8.1 % -> shaded);
# provisional until checked on other paintings.
FLAT = {"L_std_max": 15.0, "dark_pct_max": 0.03}


def wants_flat_clay(p: dict) -> bool:
    """from measured numbers only: narrow value range AND almost no dark pixels"""
    return p["L_std"] < FLAT["L_std_max"] and p["dark_pct"] < FLAT["dark_pct_max"]


def flat_clay(img: Image.Image, ids: Image.Image | None = None, paper: float = 0.84, face_step: float = 0.012,
              line: float = 0.62) -> Image.Image:
    """ambient-lit clay render (no cast shadows) -> light, even value + thin grey contours where objects (id pass) or
    faces (small value steps of the weak sun) meet; geometry stays readable, no face is darker than a contour line"""
    a = np.asarray(img.convert("L"), np.float64) / 255.0
    med = float(np.median(a))
    v = 1.0 - (1.0 - a) * (1.0 - paper) / max(1.0 - med, 1e-3)           # median -> paper value, order kept
    v = np.clip(v, paper - 0.08, 1.0)                                       # no dark faces left
    gx = np.abs(np.diff(a, axis=1, prepend=a[:, :1]))
    gy = np.abs(np.diff(a, axis=0, prepend=a[:1, :]))
    edge = (gx + gy) > face_step
    if ids is not None:
        q = np.asarray(ids.convert("RGB").resize(img.size, Image.NEAREST), np.int32)
        code = q[..., 0] + 256 * q[..., 1] + 65536 * q[..., 2]
        edge |= np.diff(code, axis=1, prepend=code[:, :1]) != 0
        edge |= np.diff(code, axis=0, prepend=code[:1, :]) != 0
    e = Image.fromarray((edge * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.GaussianBlur(0.6))
    w = np.asarray(e, np.float64) / 255.0
    v = v * (1 - w) + np.minimum(v, line) * w
    return Image.fromarray(np.clip(v * 255 + 0.5, 0, 255).astype(np.uint8)).convert("RGB")


# ---------------------------------------------------------------- 4. tone lock + drift gate


def tone_lock(img: Image.Image, p: dict, strength: float = 0.8) -> Image.Image:
    """LAB alignment toward the profile: L percentiles (p5 / p50 / p95) mapped piecewise-linearly, chroma scaled so
    its p50 / p90 match, a / b mean pulled toward the painting (temperature); shadows clamped softly at profile p5"""
    lab = srgb_to_lab(np.asarray(img.convert("RGB")))
    L, a, b = lab[..., 0], lab[..., 1], lab[..., 2]
    src = np.percentile(L, [5, 50, 95])
    dst = np.array([p["L_p5"], p["L_p50"], p["L_p95"]])
    xs = np.concatenate([[0.0], src, [100.0]])
    ys = np.concatenate([[min(p["L_p5"], src[0])], dst, [100.0]])
    order = np.argsort(xs)
    Lm = np.interp(L, xs[order], np.maximum.accumulate(ys[order]))
    Lm = np.where(Lm < p["L_p5"], p["L_p5"] - (p["L_p5"] - Lm) * 0.25, Lm)   # soft floor: nothing crushes below p5
    C = np.hypot(a, b)
    c50, c90 = np.percentile(C, 50) + 1e-6, np.percentile(C, 90) + 1e-6
    k = 0.5 * (p["C_p50"] / c50 + p["C_p90"] / c90)
    a2 = (a - a.mean()) * k + a.mean() + (p["a_mean"] - a.mean())
    b2 = (b - b.mean()) * k + b.mean() + (p["b_mean"] - b.mean())
    out = np.stack([L + strength * (Lm - L), a + strength * (a2 - a), b + strength * (b2 - b)], -1)
    return Image.fromarray(lab_to_srgb(out))


# Gate limits. Tone drift (lightness / contrast / crush / cast) is what tone_lock fixes, so it is judged AFTER the lock
# (reject only if the lock cannot bring it back); line work cannot be removed by a tone curve, so dark-outline density is
# judged on the RAW restyle against the painting's own density. NOTE: edge_excess = 2.0 was chosen while looking at
# one city's two street sets (12-01); treat it as provisional until checked on other paintings.
# dark_mass: biggest dark blob (after the lock) may be at most dark_mass_x times the painting's own biggest one, never
# less than dark_mass_floor of the frame. Same caveat: chosen 12-02 on two cities' street sets (shadow walls rejected,
# dark foliage the painting itself has kept); provisional.
# warm / neutral balance (12-02, after Hodogaya's restyle turned its warm beige houses grey-blue while the mean cast
# stayed inside dab): after the lock, the lit-surface grey share may exceed the painting's by at most neutral_excess,
# the warm share may fall short by at most warm_deficit, and warm b* may differ by at most warm_db. Provisional.
GATE = {"dL_mean": 8.0, "L_std_ratio": 1.35, "dab": 6.0, "dark_crush": 0.04, "edge_excess": 2.0, "edge_floor": 0.006,
        "dark_mass_x": 4.0, "dark_mass_floor": 0.03, "neutral_excess": 0.12, "warm_deficit": 0.12, "warm_db": 6.0}


def drift(img: Image.Image, p: dict) -> dict:
    lab = _work_lab(img)
    L = lab[..., 0]
    der = dark_edge_ratio(lab)
    return {"dL_mean": round(float(L.mean() - p["L_mean"]), 2),
            "L_std_ratio": round(float(L.std() / max(p["L_std"], 1e-6)), 3),
            "dab": round(float(np.hypot(lab[..., 1].mean() - p["a_mean"], lab[..., 2].mean() - p["b_mean"])), 2),
            "dark_crush": round(float((L < p["L_p5"] - 8).mean()), 4),
            "dark_blob": round(dark_blob(L, p["L_p5"] + DARK_MARGIN), 4),
            "dark_edge_ratio": round(der, 5),
            **{k: v for k, v in warm_neutral(lab).items() if k != "n"}}


def gate(raw: Image.Image, p: dict, limits: dict = GATE, locked: Image.Image | None = None,
         obj_mask: np.ndarray | None = None) -> dict:
    """raw = the restyle as received; locked = tone_lock(raw) (computed if not given). Returns ok, reasons, both drifts.
    obj_mask (building pixels of this view, same size as raw) + p["bld_*"] (building_profile) enable the warm / neutral
    balance check on the lit building surfaces; without them it is skipped (whole-frame balance depends on what the
    view happens to contain - sky, fields - so it is reported in the drift but never judged)."""
    d_raw = drift(raw, p)
    if locked is None:
        locked = tone_lock(raw, p)
    d = drift(locked, p)
    why = []
    edge_cap = max(limits["edge_floor"], p["dark_edge_ratio"] * limits["edge_excess"])
    if d_raw["dark_edge_ratio"] > edge_cap:
        why.append(f"line work: dark outline density {d_raw['dark_edge_ratio']:.4f} > {edge_cap:.4f}"
                   + ("" if p["has_ink_outlines"] else " (painting has no ink outlines)"))
    if abs(d["dL_mean"]) > limits["dL_mean"]:
        why.append(f"after lock: mean lightness off by {d['dL_mean']:+.1f}")
    if d["L_std_ratio"] > limits["L_std_ratio"]:
        why.append(f"after lock: contrast x{d['L_std_ratio']:.2f} of the painting")
    if d["dab"] > limits["dab"]:
        why.append(f"after lock: colour cast {d['dab']:.1f}")
    if d["dark_crush"] > limits["dark_crush"]:
        why.append(f"after lock: {d['dark_crush'] * 100:.1f}% below the painting's darkest")
    mass_cap = max(limits["dark_mass_floor"], p.get("dark_blob_max", 0.0) * limits["dark_mass_x"])
    if d["dark_blob"] > mass_cap:
        why.append(f"after lock: dark mass {d['dark_blob'] * 100:.1f}% of frame in one area > {mass_cap * 100:.1f}%")
    if obj_mask is not None and p.get("bld_neutral_share") is not None:
        lk = locked.convert("RGB")
        if (lk.width, lk.height) != (obj_mask.shape[1], obj_mask.shape[0]):
            lk = lk.resize((obj_mask.shape[1], obj_mask.shape[0]), Image.LANCZOS)
        wb = warm_neutral(srgb_to_lab(np.asarray(lk)), obj_mask)
        d.update({"bld_" + k: v for k, v in wb.items()})
        if wb["neutral_share"] is not None and wb["n"] >= 2000:
            why += warm_balance_why({k: wb[k] for k in ("neutral_share", "warm_share", "warm_b")},
                                    {k: p["bld_" + k] for k in ("neutral_share", "warm_share", "warm_b")}, limits, "buildings")
    return {"ok": not why, "why": why, "raw": d_raw, "locked": d}


def warm_balance_why(d: dict, p: dict, limits: dict = GATE, what: str = "lit surfaces") -> list:
    """reasons a frame's lit surfaces are cooler / greyer than the painting's (empty list = fine)"""
    why = []
    if p.get("neutral_share") is None or d.get("neutral_share") is None:
        return why
    if d["neutral_share"] > p["neutral_share"] + limits["neutral_excess"]:
        why.append(f"after lock: {d['neutral_share'] * 100:.0f}% of {what} grey (painting {p['neutral_share'] * 100:.0f}%)")
    if d["warm_share"] < p["warm_share"] - limits["warm_deficit"]:
        why.append(f"after lock: only {d['warm_share'] * 100:.0f}% of {what} warm (painting {p['warm_share'] * 100:.0f}%)")
    if p.get("warm_b") is not None and d.get("warm_b") is not None and abs(d["warm_b"] - p["warm_b"]) > limits["warm_db"]:
        why.append(f"after lock: {what} warm b* {d['warm_b']:.1f} vs painting {p['warm_b']:.1f}")
    return why


# ---------------------------------------------------------------- CLI


def city_profile(city: Path) -> tuple[dict, Path]:
    spec = json.loads((city / "spec.json").read_text(encoding="utf-8"))
    painting = city / spec.get("painting", {}).get("file", "painting.jpg")
    return profile(painting), painting


def main():
    cmd, city, imgs = sys.argv[1], Path(sys.argv[2]), [Path(x) for x in sys.argv[3:]]
    p, painting = city_profile(city)
    bundle = imgs[0].resolve().parent.parent if imgs else None      # <bundle>/skin/restyle_<cam>.png
    if cmd == "gate" and bundle is not None:
        p.update(building_profile(painting, bundle))
    for f in imgs:
        im = Image.open(f).convert("RGB")
        if cmd == "gate":
            cam = f.stem[len("restyle_"):] if f.stem.startswith("restyle_") else f.stem
            g = gate(im, p, obj_mask=object_mask(bundle, cam, size=im.size))
            r, l = g["raw"], g["locked"]
            print(f"{f.name:28s} {'PASS  ' if g['ok'] else 'REJECT'} raw: contrast x{r['L_std_ratio']:.2f} crush {r['dark_crush']:.3f} "
                  f"edges {r['dark_edge_ratio']:.4f} | locked: contrast x{l['L_std_ratio']:.2f} crush {l['dark_crush']:.3f} "
                  f"dL {l['dL_mean']:+.1f} cast {l['dab']:.1f} mass {l['dark_blob']:.3f} bld grey {l.get('bld_neutral_share')} "
                  f"warm {l.get('bld_warm_share')}/b{l.get('bld_warm_b')}  "
                  f"{'; '.join(g['why'])}")
        elif cmd == "lock":
            raw = f.parent / "restyle_raw"
            raw.mkdir(exist_ok=True)
            if not (raw / f.name).exists():
                shutil.copy2(f, raw / f.name)
            tone_lock(Image.open(raw / f.name), p).save(f)
            print(f.name, "locked")


if __name__ == "__main__":
    main()
